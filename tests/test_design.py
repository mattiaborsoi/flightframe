"""The two posters as pictures: what must stay true of the drawing however
the layout changes. Layout itself is judged by eye (tools/preview_posters.py);
these are the mistakes that a look at one sample render does not catch.

Run with:  python -m unittest discover tests
"""
from __future__ import annotations

import re
import time
import unittest
from datetime import date, datetime, timedelta

from flightframe import canvas, names, units
from flightframe.render import charge, flight, next as board, world_map
from flightframe.tracking import AIRBORNE, LANDED, SCHEDULED, Session

M = units.get("metric")


class NoShapes:
    def get(self, code):
        return None


def session(phase: str, now: float) -> Session:
    s = Session(key="row1", flight_no="BA117", owner="t", created_at=now,
                fa_flight_id="BAW117-1-airline-1p", ident_iata="BA117",
                ident_icao="BAW117", airline_icao="BAW",
                origin={"iata": "LHR", "city": "London", "tz": "Europe/London"},
                destination={"iata": "JFK", "city": "New York",
                             "tz": "America/New_York"},
                registration="G-VIIF", aircraft_type="B772", phase=phase,
                route_km=5546.0, last_try_at=now - 60, last_ok_at=now - 60)
    s.times = {"sched_out": now + 3600, "est_out": now + 3600,
               "sched_on": now + 9 * 3600, "est_on": now + 9 * 3600}
    if phase != SCHEDULED:
        s.times.update(act_out=now - 4 * 3600, act_off=now - 4 * 3600 + 900,
                       est_on=now + 3 * 3600)
        s.position = {"lat": 52.0, "lon": -38.5, "alt_ft": 37_000.0,
                      "gs": 480.0, "heading": 262, "change": "-",
                      "ts": now - 120}
    if phase == LANDED:
        s.times["act_on"] = now - 300
    return s


def texts(svg: str) -> list[tuple[str, float, str]]:
    """(first font family, size, content) of every piece of text."""
    out = []
    for m in re.finditer(r'<text [^>]*font-family="([^",]+)[^"]*"[^>]*'
                         r'font-size="([\d.]+)"[^>]*>([^<]*)</text>', svg):
        out.append((m.group(1), float(m.group(2)), m.group(3)))
    return out


def rows(n: int, start: date) -> list[dict]:
    return [dict(id=i, flight_no=f"SK{900 + i}",
                 date=str(start + timedelta(days=2 + 5 * i)), dep_time="12:15",
                 arr_time="07:30", arr_day_offset=1, origin="CPH",
                 destination="SFO", origin_city="Copenhagen",
                 destination_city="San Francisco", aircraft="Airbus A350-900",
                 airline_icao="SAS", airline_name="SAS") for i in range(n)]


class FlightPoster(unittest.TestCase):
    def setUp(self):
        self.now = time.time()
        self.at = datetime.fromtimestamp(self.now).astimezone()

    def draw(self, s, at=None, **kw):
        kw.setdefault("lang", "en")
        return flight.render(s, label="Test", shapes=NoShapes(), units=M,
                             now=at or self.at, **kw).svg()

    def test_landed_poster_is_byte_stable(self):
        """The landed poster used to count down its own thirty minutes on
        the glass, and so repainted the panel every time it was looked at."""
        s = session(LANDED, self.now)
        self.assertEqual(self.draw(s),
                         self.draw(s, self.at + timedelta(minutes=12)))

    def test_every_phase_in_both_languages_with_and_without_a_next_flight(self):
        foot = ("Next", "New York → London", "BA112 · 12/Dec/2026 · 18:30")
        for phase in (SCHEDULED, AIRBORNE, LANDED):
            for lang in ("en", "it"):
                for footnote in (foot, None):
                    with self.subTest(phase=phase, lang=lang, foot=bool(footnote)):
                        svg = self.draw(session(phase, self.now), lang=lang,
                                        footnote=footnote)
                        self.assertNotIn("None", svg)
                        self.assertIn("LHR", svg)
                        self.assertIn("JFK", svg)

    def test_the_aircraft_is_named_not_coded(self):
        svg = self.draw(session(SCHEDULED, self.now))
        self.assertIn("Boeing 777-200", svg)

    def test_no_dead_cells_before_take_off_or_after_landing(self):
        """Half the old poster was three stat boxes showing a dash for the
        two hours before take-off."""
        for phase in (SCHEDULED, LANDED):
            dashes = [t for _, _, t in texts(self.draw(session(phase, self.now)))
                      if t.strip() == "—"]
            self.assertEqual(dashes, [], phase)

    def test_nothing_is_set_smaller_than_the_panel_can_hold(self):
        s = session(AIRBORNE, self.now)
        s.hint = {"airline": "Scandinavian Airlines System"}
        s.origin["city"], s.destination["city"] = "Rio de Janeiro", "San Francisco"
        foot = ("Next", "San Francisco → Rio de Janeiro",
                "UA1234 · 14/Dec/2026 · 09:10")
        for lang in ("en", "it"):
            for family, size, content in texts(self.draw(s, lang=lang,
                                                         footnote=foot)):
                self.assertGreaterEqual(size, 23.0, content)

    def test_the_display_face_is_never_asked_for_an_arrow(self):
        """Barlow Condensed has no arrow glyph; one set in it prints as an
        empty box. The route to the next flight is where it happened."""
        foot = ("Next", "New York → London", "BA112 · 12/Dec/2026 · 18:30")
        for phase in (SCHEDULED, AIRBORNE, LANDED):
            for family, _, content in texts(self.draw(session(phase, self.now),
                                                      footnote=foot)):
                if family == "Barlow Condensed":
                    self.assertNotIn("→", content)

    def test_long_text_is_fitted_to_its_column(self):
        s = session(SCHEDULED, self.now)
        s.terminal_origin, s.gate_origin = "5", "B36"
        svg = self.draw(s, lang="it")
        where = [(f, size, t) for f, size, t in texts(svg) if "Uscita B36" in t]
        self.assertTrue(where)
        for family, size, content in where:
            if family == "Barlow Condensed":
                self.assertLessEqual(
                    canvas.measure(content, size, family=canvas.DISPLAY,
                                   weight="700"), 490)

    def test_distance_to_go_agrees_with_the_percentage(self):
        """The percentage follows the reported position. The tracker's own
        distance to go follows the clock, and beside that percentage it read
        "2,465 km of 5,546 km (47% flown)"."""
        ends = (world_map.lookup_airport("LHR"), world_map.lookup_airport("JFK"))
        p = world_map.route_progress(*ends, (52.0, -38.5))
        said = [t for _, _, t in texts(self.draw(session(AIRBORNE, self.now),
                                                 coords=ends))]
        self.assertIn(f"of 5,546 km ({p * 100:,.0f}% flown)", said)
        self.assertIn(f"{5546 * (1 - p):,.0f} km", said)
        self.assertIn(f"{p * 100:,.0f}%", said)

    def test_a_flight_in_the_air_is_never_shown_as_arrived(self):
        s = session(AIRBORNE, self.now)
        s.position.update(lat=40.64, lon=-73.78)        # over the runway
        said = [t for _, _, t in texts(self.draw(s))]
        self.assertIn("98%", said)
        self.assertNotIn("100%", said)

    def test_the_reading_says_how_old_it_is_in_plain_words(self):
        for lang, want in (("en", ("Altitude", "Speed")),
                           ("it", ("Quota", "Velocità"))):
            said = [t for _, _, t in texts(self.draw(session(AIRBORNE, self.now),
                                                     lang=lang))]
            stamp = f"{datetime.fromtimestamp(self.now - 120, self.at.tzinfo):%H:%M}"
            self.assertTrue(any(t.endswith(stamp) and len(t) > 8 for t in said),
                            said)
            for word in want:
                self.assertIn(word, said)
            for jargon in ("ALT", "SPD", "VEL", "HDG 262°", "ROTTA 262°"):
                self.assertNotIn(jargon, said)

    def test_an_unknown_type_code_is_not_a_headline(self):
        """A type the table does not know came out as "C208" in 52 px
        display type. It stays in the banner; the cell says something a
        reader can use."""
        for phase in (SCHEDULED, AIRBORNE, LANDED):
            s = session(phase, self.now)
            s.aircraft_type = "c208"
            if phase == AIRBORNE:
                s.last_ok_at = self.now - 3 * 3600      # no live data
            foot = ("Next", "New York → London", "BA112 · 12/Dec/2026 · 18:30")
            for family, size, content in texts(self.draw(s, footnote=foot)):
                if "C208" in content.upper():
                    self.assertEqual(family, "IBM Plex Mono", content)
                    self.assertLess(size, 30, content)
            self.assertNotIn("None", self.draw(s))

    def test_a_long_airline_name_does_not_run_into_the_phase(self):
        s = session(SCHEDULED, self.now)
        s.hint = {"airline": "Scandinavian Airlines System Denmark Norway"}
        s.airline_icao = "ZZZ"
        svg = self.draw(s, lang="it")                 # the longest phase word
        mono = [(size, t) for f, size, t in texts(svg)
                if f == "IBM Plex Mono" and "G-VIIF" in t and "·" in t]
        phase_w = canvas.measure("NON ANCORA IN VOLO", 54,
                                 family=canvas.DISPLAY, weight="700", spacing=2)
        for size, content in mono[:1]:
            self.assertLessEqual(
                canvas.measure(content, size, family=canvas.MONO, weight="600"),
                1114 - 86 - phase_w - 40)


class TravelBoard(unittest.TestCase):
    def test_every_length_of_list_in_both_languages(self):
        today = date(2026, 12, 6)
        now = datetime(2026, 12, 6, 12, 0)
        for n in range(0, 10):
            for lang in ("en", "it"):
                with self.subTest(n=n, lang=lang):
                    svg = board.render(rows(n, today), name="Sam", lang=lang,
                                       now=now, shapes=None).svg()
                    self.assertNotIn("None", svg)
                    for _, size, content in texts(svg):
                        self.assertGreaterEqual(size, 23.0, content)

    def test_the_header_counts_the_flights_in_words(self):
        """It read "05 FLIGHTS": a zero-padded figure and no word for what
        kind of flights they are."""
        today, now = date(2026, 12, 6), datetime(2026, 12, 6, 12, 0)
        for n, lang, want in ((5, "en", "5 UPCOMING FLIGHTS"),
                              (1, "en", "1 UPCOMING FLIGHT"),
                              (5, "it", "5 VOLI IN PROGRAMMA"),
                              (1, "it", "1 VOLO IN PROGRAMMA")):
            said = [t for _, _, t in texts(board.render(
                rows(n, today), name="Sam", lang=lang, now=now).svg())]
            self.assertIn(want, said)

    def test_the_board_has_no_colophon(self):
        """The last row repeated the name from the title and named the
        poster. Nothing is drawn below the content's bottom edge, and with
        nothing queued the map runs down to it."""
        today, now = date(2026, 12, 6), datetime(2026, 12, 6, 12, 0)
        for n in range(0, 10):
            for lang in ("en", "it"):
                with self.subTest(n=n, lang=lang):
                    said = texts(board.render(rows(n, today), name="Sam",
                                              lang=lang, now=now).svg())
                    for _, _, content in said:
                        self.assertNotIn("TRAVEL BOARD", content)
                        self.assertNotIn("TABELLONE", content)
                        self.assertNotEqual(content, "SAM")
        self.assertNotIn("board_tag", board.STRINGS["en"])
        alone = board.render(rows(1, today), name="Sam", now=now).svg()
        self.assertIn(f'height="{board.BOTTOM - 712}"', alone)

    def test_the_board_is_byte_stable_within_a_day(self):
        today = date(2026, 12, 6)
        a = board.render(rows(3, today), name="Sam",
                         now=datetime(2026, 12, 6, 8, 0)).svg()
        b = board.render(rows(3, today), name="Sam",
                         now=datetime(2026, 12, 6, 21, 40)).svg()
        self.assertEqual(a, b)

    def test_yellow_never_carries_pale_text(self):
        """Within a week the banner is yellow, and paper-coloured type on
        yellow cannot be read on this panel: it must switch to ink."""
        label, band, ink = board._countdown(5, board.STRINGS["en"])
        self.assertEqual(band, "yellow")
        self.assertEqual(ink, board.palette.INK)
        for days in (0, 1, 30):
            _, band, ink = board._countdown(days, board.STRINGS["en"])
            self.assertNotEqual(band, "yellow")
            self.assertEqual(ink, board.palette.PAPER)

    def test_the_next_flight_is_not_described_twice(self):
        """Times, aircraft and distance were each printed two or three
        times, and the stub said "Gate TBA" for weeks."""
        today, now = date(2026, 12, 6), datetime(2026, 12, 6, 12, 0)
        one = rows(1, today)
        said = [t for _, _, t in texts(
            board.render(one, name="Sam", now=now).svg())]
        self.assertEqual(len([t for t in said if "A350" in t]), 1)
        self.assertEqual(len([t for t in said if "12:15" in t]), 1)
        self.assertEqual(len([t for t in said if t.endswith(" km")]), 1)
        self.assertFalse([t for t in said if "TBA" in t])
        # Once there is a gate it takes the distance's place in the stub,
        # and the distance moves onto the map.
        one[0].update(dep_terminal="3", dep_gate="B7")
        said = [t for _, _, t in texts(
            board.render(one, name="Sam", now=now).svg())]
        self.assertTrue([t for t in said if "Gate B7" in t])
        self.assertEqual(len([t for t in said if t.endswith(" km")]), 1)
        # A late flight: the stub says so, and the times move up.
        one[0].update(delay_min=35)
        said = [t for _, _, t in texts(
            board.render(one, name="Sam", now=now).svg())]
        self.assertEqual(len([t for t in said if "12:15" in t]), 1)

    def test_the_route_map_stays_while_the_whole_list_fits_under_it(self):
        """It was drawn for three flights or fewer, and the owner's own
        list of five showed none."""
        today, now = date(2026, 12, 6), datetime(2026, 12, 6, 12, 0)
        for n in range(1, 9):
            svg = board.render(rows(n, today), name="Sam", now=now).svg()
            self.assertEqual("next-hero-map" in svg, n <= 5, n)
            if n <= 5:           # and no flight is pushed off the page
                for i in range(n):
                    self.assertIn(f"SK{900 + i}", svg)

    def test_the_board_speaks_the_frame_s_units(self):
        svg = board.render(rows(1, date(2026, 12, 6)), name="Sam",
                           now=datetime(2026, 12, 6, 12, 0),
                           units=units.get("aviation")).svg()
        self.assertFalse([t for _, _, t in texts(svg) if t.endswith(" km")])

    def test_booked_aircraft_names_still_find_their_shape(self):
        """The row says "Airbus A350-900"; the shape library wants A359.
        Passing the name straight through draws no aeroplane at all."""
        asked = []

        class Shapes:
            def get(self, code):
                asked.append(code)
                return None

        board.render(rows(2, date(2026, 12, 6)), name="Sam",
                     now=datetime(2026, 12, 6, 12, 0), shapes=Shapes())
        self.assertIn("A359", asked)
        self.assertNotIn("Airbus A350-900", asked)


class RouteMap(unittest.TestCase):
    def test_distance(self):
        km = world_map.haversine_km(world_map.lookup_airport("LHR"),
                                    world_map.lookup_airport("JFK"))
        self.assertAlmostEqual(km, 5540, delta=40)

    def test_a_route_across_the_date_line_stays_in_one_piece(self):
        arc = world_map._unwrap(world_map.great_circle_points(
            world_map.lookup_airport("HND"), world_map.lookup_airport("LAX")))
        lons = [lon for _, lon in arc]
        self.assertLess(max(lons) - min(lons), 180)
        self.assertTrue(all(abs(b - a) < 20 for a, b in zip(lons, lons[1:])))

    def test_progress_along_the_route(self):
        lhr, jfk = (world_map.lookup_airport(c) for c in ("LHR", "JFK"))
        halfway = world_map.great_circle_points(lhr, jfk, 100)[50]
        self.assertAlmostEqual(world_map.route_progress(lhr, jfk, halfway),
                               0.5, delta=0.02)
        self.assertLess(world_map.route_progress(lhr, jfk, lhr), 0.02)
        # Off the Californian coast on the way in from Tokyo: the route
        # crosses the date line and the position is on its far side.
        hnd, lax = (world_map.lookup_airport(c) for c in ("HND", "LAX"))
        self.assertGreater(world_map.route_progress(hnd, lax, (34.5, -121.0)),
                           0.9)

    def test_the_coastline_puts_airports_on_land(self):
        """The first map was sketched by hand and had Rome in the sea."""
        # City centres, not runways: Fiumicino, Nice and Kansai sit on the
        # shore or on reclaimed land, within the 0.04° the outline is
        # thinned by (under two pixels at the tightest zoom).
        for name, lat, lon in (("Rome", 41.9, 12.5), ("London", 51.5, -0.1),
                               ("Basel", 47.56, 7.59), ("Paris", 48.86, 2.35),
                               ("Seoul", 37.57, 126.98), ("Milan", 45.46, 9.19),
                               ("Madrid", 40.42, -3.70)):
            self.assertTrue(world_map.is_land(lat, lon), name)
        for iata in ("LHR", "BSL", "CDG", "MAD", "FRA"):
            self.assertTrue(world_map.is_land(*world_map.lookup_airport(iata)),
                            iata)
        for lat, lon in ((40.0, 12.0),      # Tyrrhenian Sea
                         (45.0, -30.0),     # mid-Atlantic
                         (45.5, -4.0),      # Bay of Biscay
                         (42.0, 51.0)):     # Caspian Sea
            self.assertFalse(world_map.is_land(lat, lon), (lat, lon))

    def test_the_cut_along_the_date_line_is_not_drawn_as_a_coast(self):
        c = canvas.Canvas()
        world_map.render_route_map(c, x=86, y=332, width=1028, height=460,
                                   origin_iata="HND", dest_iata="LAX")
        coasts = re.findall(r'<path d="([^"]+)" fill="none"', c.svg())
        self.assertTrue(coasts)
        for d in coasts:
            for stroke in d.split("M")[1:]:
                xs = [float(p.split()[0]) for p in stroke.split("L")]
                ys = [float(p.split()[1]) for p in stroke.split("L")]
                for i in range(1, len(xs)):
                    upright = abs(xs[i] - xs[i - 1]) < 0.2
                    self.assertFalse(upright and abs(ys[i] - ys[i - 1]) > 40,
                                     "a long upright stroke: the 180° seam")

    def test_unknown_airports_still_draw_a_route(self):
        c = canvas.Canvas()
        world_map.render_route_map(c, x=86, y=332, width=1028, height=460,
                                   origin_iata="XQP", dest_iata="ZZZ")
        self.assertIn("XQP", c.svg())
        self.assertIn("ZZZ", c.svg())

    def _border_dots(self, lines=None, **route):
        """The border dots of one map as [(x, y)], and the ink they are in."""
        from unittest.mock import patch
        boxed = None if lines is None else [
            ((min(l[0::2]), min(l[1::2]), max(l[0::2]), max(l[1::2])), l)
            for l in lines]
        c = canvas.Canvas()
        with patch.object(world_map, "_BORDERS",
                          world_map.borders() if boxed is None else boxed):
            world_map.render_route_map(c, x=86, y=712, width=1028, height=802,
                                       **route)
        found = re.findall(r'<path class="borders" d="([^"]+)" fill="([^"]+)"',
                           c.svg())
        if not found:
            return [], None, c.svg()
        self.assertEqual(len(found), 1)
        d, fill = found[0]
        dots = [(int(a), int(b)) for a, b in
                re.findall(r"M(-?\d+) (-?\d+)h2v2h-2z", d)]
        # Nothing in the path but whole-pixel 2x2 squares.
        self.assertEqual("".join(f"M{px} {py}h2v2h-2z" for px, py in dots), d)
        return dots, fill, c.svg()

    def test_country_borders_are_black_dots_on_whole_pixels(self):
        """A dashed hairline is all anti-aliasing, and grey comes out of
        the panel's six inks as green and yellow specks. Each dot is a
        whole 2x2 pixels, and black: the route stays the only blue line
        on the land."""
        from flightframe import palette
        dots, fill, svg = self._border_dots(origin_iata="LHR", dest_iata="BSL")
        self.assertGreater(len(dots), 300)
        self.assertEqual(fill, palette.INK)
        self.assertEqual(len(dots), len(set(dots)))
        for px, py in dots:
            self.assertTrue(84 <= px <= 1114 and 710 <= py <= 1514, (px, py))
        # Basel sits where three countries meet; London is on an island.
        ends = re.findall(r'<circle cx="([\d.]+)" cy="([\d.]+)" r="10"', svg)
        (lx, ly), (bx, by) = [(float(a), float(b)) for a, b in ends[:2]]

        def nearest(x, y):
            return min(((px - x) ** 2 + (py - y) ** 2) ** 0.5 for px, py in dots)
        self.assertLess(nearest(bx, by), 30)
        self.assertGreater(nearest(lx, ly), 50)     # the coast at Dunkirk

    def test_a_border_is_one_dot_every_six_pixels(self):
        dots, _, _ = self._border_dots([[0.0, 49.0, 8.0, 49.0]],
                                       origin_iata="LHR", dest_iata="BSL")
        self.assertGreater(len(dots), 20)
        self.assertEqual(len({py for _, py in dots}), 1)
        xs = sorted(px for px, _ in dots)
        self.assertEqual({b - a for a, b in zip(xs, xs[1:])}, {6})

    def test_a_border_too_short_to_read_is_left_out(self):
        """On a map of half the world the Balkans are a tangle of specks."""
        dots, _, _ = self._border_dots([[6.0, 49.0, 6.3, 49.0]],
                                       origin_iata="LHR", dest_iata="HND")
        self.assertEqual(dots, [])
        dots, _, _ = self._border_dots([[6.0, 49.0, 6.3, 49.0],
                                        [60.0, 50.0, 80.0, 50.0]],
                                       origin_iata="LHR", dest_iata="HND")
        self.assertTrue(dots)
        self.assertEqual(len({py for _, py in dots}), 1)

    def test_a_map_without_the_border_file_still_draws(self):
        dots, _, svg = self._border_dots([], origin_iata="LHR", dest_iata="BSL")
        self.assertEqual(dots, [])
        self.assertIn("LHR", svg)

    def test_the_border_file_is_lines_of_lon_lat_pairs(self):
        lines = world_map.borders()
        self.assertGreater(len(lines), 300)
        for (west, south, east, north), line in lines:
            self.assertEqual(len(line) % 2, 0)
            self.assertGreaterEqual(len(line), 4)
            self.assertTrue(-180 <= west <= east <= 180, (west, east))
            self.assertTrue(-90 <= south <= north <= 90, (south, north))

    def test_the_flown_line_ends_at_the_aeroplane(self):
        """Progress comes from the clock, the position from a radar return
        a few minutes old; drawn separately they disagree on the glass."""
        drawn = []

        class Shape:
            def group(self, x, y, size, **kw):
                drawn.append((x, y))
                return ""

        c = canvas.Canvas()
        world_map.render_route_map(
            c, x=86, y=332, width=1028, height=460, origin_iata="LHR",
            dest_iata="JFK", progress=0.9, live_pos=(52.0, -20.0),
            heading=270, aircraft_shape=Shape(), show_plane=True)
        flown = re.findall(r'<polyline points="([^"]+)"[^>]*stroke-width="6.0"',
                           c.svg())
        self.assertTrue(flown and drawn)
        end_x, end_y = map(float, flown[0].split()[-1].split(","))
        self.assertLess(abs(end_x - drawn[0][0]), 40)
        self.assertLess(abs(end_y - drawn[0][1]), 40)


class ChargePoster(unittest.TestCase):
    def test_both_languages_readable_and_unchanging(self):
        for lang in ("en", "it"):
            svg = charge.render(label="Sample frame", lang=lang).svg()
            self.assertEqual(svg, charge.render(label="Sample frame",
                                                lang=lang).svg())
            said = texts(svg)
            for line in charge.STRINGS[lang]:
                self.assertIn(line, [t for _, _, t in said])
            # The frame knows only that the voltage is low: no figures.
            self.assertFalse([t for _, _, t in said if "%" in t])
            for _, size, content in said:
                self.assertGreaterEqual(size, 23.0, content)


class Type(unittest.TestCase):
    def test_measure_and_fit(self):
        wide = canvas.measure("Terminal 5 · Uscita B36", 60,
                              family=canvas.DISPLAY, weight="700")
        self.assertGreater(wide, 0)
        self.assertEqual(canvas.fit("LHR", 60, 900, family=canvas.DISPLAY), 60)
        fitted = canvas.fit("Terminal 5 · Uscita B36", 60, wide / 2,
                            family=canvas.DISPLAY, weight="700")
        self.assertAlmostEqual(fitted, 30, delta=1)
        self.assertEqual(canvas.fit("x" * 400, 60, 100), 23.0)

    def test_type_names(self):
        self.assertEqual(names.type_name("B772"), "Boeing 777-200")
        self.assertEqual(names.type_name("a20n"), "Airbus A320neo")
        self.assertEqual(names.type_name("C208"), "C208")
        self.assertIsNone(names.type_name(None))


if __name__ == "__main__":
    unittest.main()
