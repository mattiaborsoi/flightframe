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

    def test_both_languages_have_every_string(self):
        script = web.PAGE[web.PAGE.index("const I18N = {"):
                          web.PAGE.index("const MONTHS")]
        en_block, it_block = script.split("\n  it: {")
        keys = lambda block: set(re.findall(r"^    (\w+):", block, re.M))
        en, it = keys(en_block), keys(it_block)
        self.assertGreater(len(en), 80)
        self.assertEqual(en ^ it, set())
        # Everything the markup and the scripts ask for is in the table.
        page = _dashboard()
        asked = set(re.findall(
            r'data-i18n(?:-placeholder|-title|-aria)?="(\w+)"', page))
        asked |= set(re.findall(r"""\bT\(\s*['"](\w+)['"]""", page))
        self.assertGreater(len(asked), 60)
        self.assertEqual(asked - en, set())

    def test_an_old_file_is_not_called_stale_when_nothing_should_change(self):
        # The renderer skips the write when the picture is the same, so only
        # a flight in the air and a board with a countdown must keep moving.
        rule = web.PAGE[web.PAGE.index("function freshnessClass"):
                        web.PAGE.index("async function poll")]
        self.assertIn("if (t.status !== 'airborne') return '';", rule)
        self.assertIn("if (!counting) return '';", rule)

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
        # The second household reads Italian.
        test_tenancy.Tenancy.reg.tenant_update("t2", {"lang": "it"})

    @classmethod
    def tearDownClass(cls):
        test_tenancy.Tenancy.tearDownClass()

    def _get(self, path, cookie=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            headers={"Cookie": cookie} if cookie else {})
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.read().decode("utf-8")

    def _cookie(self, email, password):
        _, _, headers = test_tenancy._call(
            self.port, "/login", "POST", {"email": email, "password": password})
        return headers.get("Set-Cookie", "").split(";")[0]

    def test_the_dashboard_arrives_whole(self):
        page = self._get("/", self._cookie("a@example.com", "pw-a"))
        self.assertNotIn("<!--SETTINGS-->", page)
        self.assertNotIn("__DESIGNS__", page)
        self.assertNotIn("__LANG__", page)
        self.assertIn('<html lang="en">', page)
        self.assertIn('id="settings"', page)
        self.assertLess(page.index('id="flights"'), page.index("</main>"))
        self.assertIn('["next", "Flying next"', page)

    def test_an_italian_household_gets_an_italian_page(self):
        page = self._get("/", self._cookie("b@example.com", "pw-b"))
        self.assertIn('<html lang="it">', page)
        self.assertIn("let curLang = ('it' === 'it') ? 'it' : 'en';", page)

    def test_the_server_answers_in_the_household_s_language(self):
        bad = {"refresh_minutes": 1}
        for email, pw, refresh, nothing in (
                ("a@example.com", "pw-a", "refresh must be 3–360 minutes",
                 "Nothing was being tracked."),
                ("b@example.com", "pw-b",
                 "L’intervallo deve essere tra 3 e 360 minuti",
                 "Nessun volo era seguito.")):
            cookie = self._cookie(email, pw)
            _, body, _ = test_tenancy._call(self.port, "/api/settings", "POST",
                                            bad, cookie=cookie)
            self.assertEqual((body["ok"], body["message"]), (False, refresh))
            _, body, _ = test_tenancy._call(self.port, "/api/untrack", "POST",
                                            {}, cookie=cookie)
            self.assertEqual((body["ok"], body["message"]), (True, nothing))

    def test_a_reply_nobody_translated_goes_out_as_it_is(self):
        self.assertEqual(web.in_language("BA117: no flight found.", "it"),
                         "BA117: no flight found.")
        self.assertEqual(web.in_language("Tracking BA117: LHR to JFK.", "it"),
                         "Ora segui BA117: LHR → JFK.")
        self.assertEqual(web.in_language("Tracking stopped.", "en"),
                         "Tracking stopped.")

    def test_the_sign_in_page_says_what_the_frame_is_for(self):
        page = self._get("/login")
        self.assertIn("Your upcoming flights", page)
        self.assertNotIn("sky above", page)


if __name__ == "__main__":
    unittest.main()
