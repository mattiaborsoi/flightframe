"""Lookups against adsbdb, a public, keyless, volunteer-funded database:
flight number -> route, with airport names and coordinates. Routes are
near-static and cached on disk indefinitely.

Used for the travel board only: filling in a route when a flight is typed
in, and naming cities and airlines. It has no part in live tracking, which
is FlightAware's job (see flightaware.py and tracking.py). The volunteer
receiver network this module used to query for live positions was removed
in December 2026, after it lost or misidentified every flight of a trip.
"""
from __future__ import annotations

import json
import re
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ADSBDB = "https://api.adsbdb.com/v0"


def _get(url: str, user_agent: str, timeout: float = 20.0,
         attempts: int = 1,
         headers: dict[str, str] | None = None) -> dict[str, Any] | None:
    for attempt in range(attempts):
        req = urllib.request.Request(
            url, headers={"User-Agent": user_agent, **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
            if attempt < attempts - 1:
                time.sleep(2 * (attempt + 1))
    return None


def fetch(url: str, user_agent: str, timeout: float = 20.0,
          headers: dict[str, str] | None = None
          ) -> tuple[int | str, Any, str | None]:
    """One GET that keeps what _get throws away: (status, parsed JSON or
    None, error). The status is the HTTP code, or "error" when no answer
    arrived at all, so a caller can log a failure as a failure instead of
    as "nothing found"."""
    req = urllib.request.Request(
        url, headers={"User-Agent": user_agent, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status, body = resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, None, (exc.read() or b"").decode("utf-8", "replace")[:300]
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return "error", None, repr(exc)
    if not body.strip():
        return status, None, None
    try:
        return status, json.loads(body.decode("utf-8")), None
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return status, None, f"unreadable body: {exc!r}"


_CALLSIGN_RE = re.compile(r"^[A-Z0-9]{2,8}$")


def unpad_callsign(cs: str) -> str | None:
    """"BA0607" -> "BA607"; None when there is no padding to strip.

    Only fires on a real leading zero after a 2-character (IATA) or
    3-character (ICAO) airline code, so "SK987" and "F92538" are left
    exactly as they are.
    """
    cs = (cs or "").strip().upper()
    for n in (2, 3):
        head, tail = cs[:n], cs[n:]
        if len(tail) > 1 and tail[0] == "0" and tail.isdigit():
            return head + tail.lstrip("0")
    return None

class Enricher:
    """adsbdb lookups, cached on disk forever.

    Negative results are cached too. Plenty of callsigns — business jets,
    positioning flights, most military — simply have no route on file, and
    re-asking on every render would hammer a free service for nothing.
    """

    def __init__(self, cache_dir: Path, user_agent: str):
        self.path = cache_dir / "adsbdb.json"
        self.user_agent = user_agent
        self.cache: dict[str, Any] = {}
        if self.path.exists():
            try:
                self.cache = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self.cache = {}
        self._dirty = False

    def save(self) -> None:
        """Merge-then-replace. This cache is shared by the collector, the
        renderer, and web threads across every tenant; a plain rewrite from
        one process silently threw away entries another had just learned.
        Merging on save keeps the union (negative results included), and the
        tmp+replace makes the write atomic."""
        if not self._dirty:
            return
        merged: dict = {}
        try:
            merged = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
        merged.update(self.cache)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(merged), encoding="utf-8")
        os.replace(tmp, self.path)
        self.cache = merged
        self._dirty = False

    def _lookup(self, key: str, url: str) -> Any:
        if key in self.cache:
            return self.cache[key]
        payload = _get(url, self.user_agent)
        # Only persist a real answer. _get returns None for a network failure
        # exactly as for "nothing on file", and this cache is forever and
        # shared across tenants — caching a transient failure would blank a
        # callsign's route from every poster permanently. A genuine no-route
        # is re-queried next time (cheap; most callsigns do have a route).
        if payload is not None:
            self.cache[key] = payload
            self._dirty = True
        return payload

    def route(self, callsign: str) -> dict[str, Any] | None:
        # A transponder broadcasts whatever the crew typed, and some of it
        # is not a callsign: "BAW671 0" (a real one, seen overhead) has a
        # space in the middle, which urllib refuses to put in a URL. The
        # exception escaped into the renderer and cost that tenant its
        # whole pass — six posters — sixty times in a day.
        if not _CALLSIGN_RE.match((callsign or "").strip().upper()):
            return None
        route = self._route_exact(callsign)
        if route is not None:
            return route
        # Tickets and airline apps zero-pad the number ("BA0607"); the route
        # database stores it bare ("BA607") and answers "unknown callsign"
        # to the padded form. A padded number therefore resolved its
        # airports from the schedule API but could never be TRACKED: the
        # tracker needs this lookup for the ICAO callsign and the airport
        # coordinates, and it failed silently on every pass.
        bare = unpad_callsign(callsign)
        return self._route_exact(bare) if bare else None

    def _route_exact(self, callsign: str) -> dict[str, Any] | None:
        quoted = urllib.parse.quote(callsign.strip().upper(), safe="")
        payload = self._lookup(f"cs:{callsign}", f"{ADSBDB}/callsign/{quoted}")
        try:
            return payload["response"]["flightroute"]
        except (TypeError, KeyError):
            return None
