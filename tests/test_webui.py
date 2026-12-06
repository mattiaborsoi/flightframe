"""The dashboard and sign-in pages: the HTML the server sends.

Nothing here runs a browser. These are the mistakes a browser makes
silently: a panel mounted outside the layout, a script reaching for an
element that is not on the page, a CSS declaration it throws away, a
validation pattern it refuses to compile.
"""
from __future__ import annotations

import re
import unittest
import urllib.request

from flightframe import pages, web

import test_tenancy          # the module, so its test classes are not collected twice


def _dashboard() -> str:
    """The page as web.py assembles it, without a server."""
    return web.PAGE.replace("<!--SETTINGS-->", pages.SETTINGS_SNIPPET)


class Dashboard(unittest.TestCase):

    def test_flights_and_settings_sit_inside_the_layout(self):
        # They were once appended before </body>: outside the container,
        # under the footer.
        self.assertEqual(web.PAGE.count("<!--SETTINGS-->"), 1)
        page = _dashboard()
        main_end = page.index("</main>")
        for anchor in ('id="flights"', 'id="settings"'):
            self.assertLess(page.index(anchor), main_end, anchor)
        self.assertLess(main_end, page.index("<footer"))

    def test_scripts_only_reach_for_elements_that_exist(self):
        page = _dashboard()
        ids = set(re.findall(r'\bid="([^"]+)"', page))
        wanted = set(re.findall(r"""getElementById\(\s*['"]([^'"]+)['"]\s*\)""",
                                page))
        self.assertTrue(wanted)
        self.assertEqual(wanted - ids, set())
        # The settings and flight forms read their fields as window globals.
        for name in ("s_label", "s_lat", "s_lon", "s_units", "s_refresh",
                     "s_from", "s_until", "s_tz", "f_no", "f_date", "f_time",
                     "f_aircraft", "f_from", "f_to", "f_note"):
            self.assertIn(name, ids)

    def test_no_font_shorthand_the_browser_discards(self):
        # `font: 16px/1.35 inherit` is invalid, so the whole declaration is
        # dropped and fields fall back to 13 px, which makes iOS Safari zoom
        # the page on focus.
        for name, html in (("PAGE", web.PAGE), ("LOGIN_PAGE", pages.LOGIN_PAGE),
                           ("SETTINGS_SNIPPET", pages.SETTINGS_SNIPPET)):
            self.assertIsNone(re.search(r"\bfont\s*:[^;}]*\binherit", html), name)
        self.assertRegex(web.PAGE, r"input, select \{\s*font-family:inherit; "
                                   r"font-size:16px")

    def test_timezone_pattern_is_one_a_browser_accepts(self):
        pattern = re.search(r'id="s_tz"[^>]*\bpattern="([^"]+)"',
                            pages.SETTINGS_SNIPPET).group(1)
        # Browsers compile the attribute with the `v` flag, where a bare "/"
        # inside a character class is a syntax error; the pattern is then
        # ignored without a word.
        for cls in re.findall(r"\[[^\]]*\]", pattern):
            self.assertNotIn("/", cls)
        for good in ("Europe/London", "America/Argentina/Buenos_Aires",
                     "Etc/GMT+1", "America/Port-au-Prince"):
            self.assertIsNotNone(re.fullmatch(pattern, good), good)
        for bad in ("nonsense", "Europe/", "/London", "Europe London"):
            self.assertIsNone(re.fullmatch(pattern, bad), bad)

    def test_what_comes_from_the_server_is_escaped(self):
        # Flight numbers, notes and labels are typed by people.
        page = _dashboard()
        self.assertIn("function esc(", web.PAGE)
        for raw in ("${f.", "${t.", "' + t.label + '", '" + f.flight_no + "'):
            self.assertNotIn(raw, page)

    def test_time_to_go_never_reads_sixty_minutes(self):
        # 179.6 minutes was "2h 60m left": the hours were floored and the
        # minutes rounded separately.
        self.assertIn("const m = Math.round(t.eta_minutes);", web.PAGE)
        self.assertNotIn("Math.round(m % 60)", web.PAGE)


class Served(unittest.TestCase):
    """The same, over HTTP, as a signed-in browser gets it."""

    @classmethod
    def setUpClass(cls):
        test_tenancy.Tenancy.setUpClass()
        cls.port = test_tenancy.Tenancy.port

    @classmethod
    def tearDownClass(cls):
        test_tenancy.Tenancy.tearDownClass()

    def _get(self, path, cookie=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            headers={"Cookie": cookie} if cookie else {})
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.read().decode("utf-8")

    def test_the_dashboard_arrives_whole(self):
        _, _, headers = test_tenancy._call(self.port, "/login", "POST",
            {"email": "a@example.com", "password": "pw-a"})
        cookie = headers.get("Set-Cookie", "").split(";")[0]
        page = self._get("/", cookie)
        self.assertNotIn("<!--SETTINGS-->", page)
        self.assertNotIn("__DESIGNS__", page)
        self.assertIn('id="settings"', page)
        self.assertLess(page.index('id="flights"'), page.index("</main>"))
        self.assertIn('["next", "Flying next"', page)

    def test_the_sign_in_page_says_what_the_frame_is_for(self):
        page = self._get("/login")
        self.assertIn("Your upcoming flights", page)
        self.assertNotIn("sky above", page)


if __name__ == "__main__":
    unittest.main()
