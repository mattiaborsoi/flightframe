"""FlightAware AeroAPI: the one source of truth for a flight in progress.

Three questions, three calls:

    lookup(ident, start, end)   which dated flights carry this number?
    flight(fa_flight_id)        how is THAT flight doing: gate and runway
                                times, estimates, progress, tail, gates
    position(fa_flight_id)      where is it: altitude, speed, lat/lon

Everything after the first lookup is keyed by `fa_flight_id`, FlightAware's
own id for one dated departure. That is the whole point: yesterday's flight,
the aircraft's next leg and another aeroplane with a similar callsign each
have a different id, so none of them can be mistaken for ours.

Every call is priced, logged through apilog, and refused once the month's
spend reaches the cap. The cap lives here, in code, because the billing
portal only tells you afterwards.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from . import apilog

BASE = "https://aeroapi.flightaware.com/aeroapi"
SERVICE = "flightaware"

# USD per call, from FlightAware's published per-query prices. One "page" is
# up to 15 records and every call here asks for a single page.
PRICE = {"lookup": 0.005, "flight": 0.005, "position": 0.01}

# The personal plan includes $5 of calls a month. Stop a little short of it.
DEFAULT_CAP_USD = 4.50
# Past this share of the cap the nice-to-have calls (positions) stop, so the
# calls that decide departed/landed keep working to the end of the month.
ESSENTIAL_ONLY_AT = 0.8

Fetch = Callable[[str, dict], "tuple[int, bytes]"]


def _http(url: str, headers: dict) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read() or b""


class Client:
    def __init__(self, key: str, data_dir: Path, user_agent: str,
                 cap_usd: float = DEFAULT_CAP_USD,
                 fetch: Fetch | None = None):
        self.key = (key or "").strip()
        self.data_dir = Path(data_dir)
        self.user_agent = user_agent
        self.cap_usd = cap_usd
        self._fetch = fetch or _http

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    def spent(self) -> float:
        """This calendar month's spend so far, from the call log."""
        return apilog.month_cost(self.data_dir, SERVICE)

    def essential_only(self) -> bool:
        """True once the month's spend is close enough to the cap that
        only the calls that decide a flight's state should still be made."""
        return self.spent() >= self.cap_usd * ESSENTIAL_ONLY_AT

    # -- the three calls --------------------------------------------------

    def lookup(self, ident: str, start: float, end: float, *,
               flight: str | None = None,
               save_to: Path | None = None) -> list[dict] | None:
        """Dated flights for a flight number whose scheduled departure
        falls in [start, end]. None when the call failed; [] when it worked
        and there is nothing."""
        params = {"start": _iso(start), "end": _iso(end), "max_pages": 1}
        data = self._call("lookup", f"/flights/{_q(ident)}", params,
                          flight, save_to)
        if data is None:
            return None
        return list(data.get("flights") or [])

    def flight(self, fa_flight_id: str, *, flight: str | None = None,
               save_to: Path | None = None) -> dict | None:
        data = self._call("flight", f"/flights/{_q(fa_flight_id)}",
                          {"ident_type": "fa_flight_id", "max_pages": 1},
                          flight, save_to)
        if data is None:
            return None
        found = data.get("flights") or []
        return found[0] if found else {}

    def position(self, fa_flight_id: str, *, flight: str | None = None,
                 save_to: Path | None = None) -> dict | None:
        return self._call("position",
                          f"/flights/{_q(fa_flight_id)}/position", {},
                          flight, save_to)

    # -- plumbing ---------------------------------------------------------

    def _call(self, op: str, path: str, params: dict,
              flight: str | None, save_to: Path | None) -> dict | None:
        if not self.enabled:
            return None
        now = time.time()
        price = PRICE[op]
        if self.spent() + price > self.cap_usd:
            apilog.record(self.data_dir, SERVICE, op, status="budget",
                          flight=flight, now=now,
                          error=f"monthly cap ${self.cap_usd:.2f} reached")
            return None
        url = BASE + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        started = time.time()
        status: int | str = "error"
        error = None
        data = None
        try:
            status, body = self._fetch(url, {"x-apikey": self.key,
                                             "User-Agent": self.user_agent})
            if 200 <= status < 300:
                data = json.loads(body.decode("utf-8"))
            else:
                error = body.decode("utf-8", "replace")[:300]
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            error = repr(exc)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            error, data = f"unreadable body: {exc!r}", None
        ok = data is not None
        # Only an answered call is counted as spend; a refused or failed
        # one is logged at zero cost.
        apilog.record(self.data_dir, SERVICE, op, status=status,
                      ms=(time.time() - started) * 1000,
                      cost=price if ok else 0.0, flight=flight,
                      error=error, now=started)
        if ok and save_to is not None:
            _save_raw(save_to, op, started, data)
        return data if isinstance(data, dict) else None


def _save_raw(folder: Path, op: str, at: float, data: dict) -> None:
    """Keep the answer exactly as it arrived, for replaying a flight in a
    test or working out afterwards why the frame showed what it did."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(at))
        # Numbered, so the files sort in the order the answers arrived and
        # two calls in the same second cannot overwrite each other.
        seq = sum(1 for _ in folder.iterdir()) + 1
        (folder / f"{seq:04d}-{stamp}-{op}.json").write_text(
            json.dumps(data), encoding="utf-8")
    except OSError:
        pass


def _q(value: str) -> str:
    return urllib.parse.quote(str(value).strip(), safe="")


def _iso(epoch: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def epoch(stamp: Any) -> float | None:
    """"2026-12-03T08:43:37Z" -> seconds since 1970; None for anything else."""
    if not stamp or not isinstance(stamp, str):
        return None
    from datetime import datetime
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
