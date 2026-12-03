"""Follow one dated flight from two hours before it leaves to half an hour
after it lands.

One flight, one session, shared by every frame that shows it. A session
lives in data/tracking/active/<key>/ and is written by one process only (the
renderer); frames and the dashboard read it.

    state.json     everything known about the flight right now
    events.jsonl   every decision, with its reason, in order
    raw/           FlightAware's answers exactly as they arrived

FlightAware is the source of truth. The first lookup pins the session to one
`fa_flight_id` (one dated departure) and every later call asks about that
id, so the session cannot wander onto yesterday's flight, the aircraft's
next leg, or another aeroplane. What FlightAware reports decides the phase:

    SCHEDULED   no wheels-up time yet (it may have left the gate)
    AIRBORNE    FlightAware has an actual take-off time and no landing time
    LANDED      FlightAware has an actual landing time; held for 30 minutes

A flight is never "landed" because it went quiet, and never "airborne"
because the clock says it should be. When FlightAware cannot be reached the
session falls back to the airline schedule and says on the poster that the
progress is an estimate. Every session also has a hard end tied to the
schedule, so nothing can sit on a frame for hours after the flight is over.

The previous tracker pieced a flight together from a volunteer receiver
network: guessing the callsign, hunting for a climbing aircraft near the
airport, then following its transponder. On a six-flight trip in late 2026
it followed the wrong aircraft, declared flights landed mid-air, and left
finished flights on the frames for up to seventeen hours. All of that is
gone.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from . import airlines, flightaware
from .sources import unpad_callsign

SCHEDULED, AIRBORNE, LANDED = "scheduled", "airborne", "landed"

TAKEOVER_S = 2 * 3600        # a flight takes the glass this long before leaving
HOLD_S = 30 * 60             # and keeps it this long after landing

# Give-ups. Generous on purpose: a long delay is still the same flight.
NEVER_FOUND_S = 6 * 3600     # FlightAware never listed it, this long after departure
NEVER_LEFT_S = 24 * 3600     # listed, but no take-off this long after it was due
NEVER_LANDED_S = 3 * 3600    # airborne, but no landing this long after the estimate
UNDATED_S = 36 * 3600        # a session with no times at all

# FlightAware data older than this is not "live" any more: the poster
# switches to the schedule-based estimate and says so.
STALE_S = 45 * 60

MILE_KM = 1.609344
_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_IDENT_RE = re.compile(r"^[A-Z0-9]{3,8}$")

TIME_KEYS = ("sched_out", "est_out", "act_out", "sched_off", "est_off",
             "act_off", "sched_on", "est_on", "act_on", "sched_in", "est_in",
             "act_in")
_FA_TIME = {"sched": "scheduled", "est": "estimated", "act": "actual"}


@dataclass
class Session:
    key: str                          # "row5", "manual-<tenant>"
    flight_no: str                    # as listed or typed
    owner: str                        # tenant that listed or started it
    created_at: float
    row_id: int | None = None
    manual: bool = False
    # Frames show the session from this moment. None until a departure time
    # is known from the list or from FlightAware.
    visible_from: float | None = None
    # What the flight list knows: used to pin the right dated flight, and as
    # the clock when FlightAware cannot be reached.
    hint: dict[str, Any] = field(default_factory=dict)
    # Identity, from FlightAware.
    fa_flight_id: str | None = None
    ident_iata: str | None = None
    ident_icao: str | None = None
    airline_icao: str | None = None
    origin: dict[str, Any] | None = None       # iata, city, name, tz
    destination: dict[str, Any] | None = None
    registration: str | None = None
    aircraft_type: str | None = None           # ICAO type, e.g. B772
    # State, from FlightAware.
    phase: str = SCHEDULED
    cancelled: bool = False
    diverted: bool = False
    fa_status: str | None = None
    times: dict[str, float] = field(default_factory=dict)
    progress_percent: int | None = None
    route_km: float | None = None
    gate_origin: str | None = None
    terminal_origin: str | None = None
    gate_destination: str | None = None
    terminal_destination: str | None = None
    position: dict[str, Any] | None = None     # lat lon alt_ft gs heading change ts
    # Bookkeeping.
    last_try_at: float | None = None           # last FlightAware attempt
    last_ok_at: float | None = None            # last answer that parsed
    last_position_at: float | None = None
    lookups: int = 0
    failures: int = 0                          # consecutive
    ended_at: float | None = None
    end_reason: str | None = None

    # -- what the schedule and FlightAware say, merged --------------------

    def t(self, key: str) -> float | None:
        return self.times.get(key)

    def first(self, *keys: str) -> float | None:
        for key in keys:
            if self.times.get(key) is not None:
                return self.times[key]
        return None

    @property
    def label(self) -> str:
        return self.ident_iata or self.flight_no

    def place(self, side: str) -> dict[str, Any]:
        """Airport for 'origin' or 'destination': FlightAware's, else the
        flight list's."""
        known = getattr(self, side) or {}
        return {"iata": known.get("iata") or self.hint.get(side),
                "city": known.get("city") or self.hint.get(f"{side}_city"),
                "tz": known.get("tz")}

    @property
    def airline(self) -> str | None:
        name = airlines.lookup(self.airline_icao).name if self.airline_icao else ""
        return name or self.hint.get("airline") or None

    @property
    def dep_due(self) -> float | None:
        """Best current idea of when it leaves the gate."""
        return self.first("act_out", "est_out", "sched_out", "est_off",
                          "sched_off") or self.hint.get("dep")

    @property
    def off_due(self) -> float | None:
        """Best current idea of when it takes off."""
        return self.first("act_off", "est_off", "sched_off", "est_out",
                          "sched_out") or self.hint.get("dep")

    @property
    def arr_due(self) -> float | None:
        """Best current idea of when it lands."""
        return self.first("act_on", "est_on", "sched_on", "est_in",
                          "sched_in") or self.hint.get("arr")

    @property
    def landed_at(self) -> float | None:
        return self.first("act_on", "act_in")

    def live(self, now: float) -> bool:
        """Is FlightAware's picture of this flight recent enough to trust?"""
        return (self.fa_flight_id is not None and self.last_ok_at is not None
                and now - self.last_ok_at < STALE_S)

    def view(self, now: float) -> "View":
        return View.of(self, now)


@dataclass(frozen=True)
class View:
    """What a poster or a dashboard should say about a session right now.

    Separate from the session because it depends on the clock: progress and
    time-to-go move between FlightAware polls, and the fallback to the
    schedule is decided at the moment of looking.
    """
    phase: str
    estimated: bool                # True when built from the schedule alone
    progress: float | None         # 0..1
    eta_minutes: float | None      # None when unknown or already due
    overdue: bool                  # airborne, past its estimated landing
    remaining_km: float | None
    landed_at: float | None
    hold_minutes: float | None     # minutes left on the glass after landing
    delay_minutes: float | None    # departure delay worth mentioning
    left_gate_at: float | None     # taxiing: pushed back, not yet airborne
    position: dict[str, Any] | None
    panel_interval_s: int

    @staticmethod
    def of(s: Session, now: float) -> "View":
        phase, estimated = s.phase, False
        start, end = s.t("act_off"), s.arr_due
        landed_at = s.landed_at
        if not s.live(now):
            # FlightAware is silent: read the airline schedule instead, the
            # way a departures board would.
            status = str(s.hint.get("status") or "")
            dep, arr = s.hint.get("dep"), s.hint.get("arr")
            if phase == SCHEDULED and dep and arr and arr > dep:
                if status in ("Arrived", "Landed") and now >= arr:
                    phase, landed_at, estimated = LANDED, arr, True
                elif status in ("Departed", "EnRoute", "Approaching") \
                        and now >= dep:
                    phase, start, end, estimated = AIRBORNE, dep, arr, True
            elif phase == AIRBORNE:
                estimated = True

        progress = eta = remaining = None
        overdue = False
        if phase == LANDED:
            progress = 1.0
        elif phase == AIRBORNE:
            if start and end and end > start:
                progress = (now - start) / (end - start)
                overdue = now >= end
                eta = None if overdue else (end - now) / 60
            elif s.progress_percent is not None:
                progress = s.progress_percent / 100
            if progress is not None:
                progress = min(max(progress, 0.02), 0.98)
        if progress is not None and s.route_km:
            remaining = s.route_km * (1 - progress)

        hold = None
        if phase == LANDED and landed_at:
            hold = max(0.0, (landed_at + HOLD_S - now) / 60)

        delay = None
        if phase == SCHEDULED and s.t("sched_out") and s.t("est_out"):
            late = (s.t("est_out") - s.t("sched_out")) / 60
            delay = late if late >= 10 else None
        left_gate = s.t("act_out") if phase == SCHEDULED else None

        pos = s.position
        if pos and (estimated or phase != AIRBORNE
                    or now - (pos.get("ts") or 0) > STALE_S):
            pos = None             # numbers that old would be made up

        return View(phase=phase, estimated=estimated, progress=progress,
                    eta_minutes=eta, overdue=overdue, remaining_km=remaining,
                    landed_at=landed_at, hold_minutes=hold,
                    delay_minutes=delay, left_gate_at=left_gate, position=pos,
                    panel_interval_s=_panel_interval(
                        phase, s, eta, now,
                        late_s=now - end if overdue else None))


def _panel_interval(phase: str, s: Session, eta: float | None,
                    now: float, late_s: float | None = None) -> int:
    """How long a frame should sleep before showing this flight again.

    Every wake in the air repaints the panel, because the minutes-to-go
    figure has moved, and a repaint is what costs battery. Once the poster
    says "airborne" nothing worth a repaint happens until the landing, so
    the frame looks rarely in the climb and the cruise, a little more
    often on the way down, and often only in the last quarter of an hour,
    when the landing is what it is waiting for.

    Waiting at the gate is different: a wake that finds the same picture
    costs a few seconds of Wi-Fi and no repaint, so looking often there is
    cheap and catches the take-off.
    """
    if phase == LANDED:
        return 10 * 60
    if phase == SCHEDULED:
        off = s.off_due
        # About to go (or late): look often enough to catch the take-off.
        if off and off - 20 * 60 <= now <= off + 90 * 60:
            return 5 * 60
        return 15 * 60
    if eta is None:
        # Past its estimated landing: it is on final approach, and the
        # "any minute" poster does not change, so looking often is cheap
        # and shows the landing promptly. Long overdue, or no estimate at
        # all: stay attentive without hammering.
        if late_s is not None and late_s < 30 * 60:
            return 5 * 60
        return 10 * 60
    if eta < 15:
        return 5 * 60
    if eta < 45:
        return 10 * 60
    since_off = now - s.t("act_off") if s.t("act_off") else None
    if eta < 120 or (since_off is not None and since_off < 20 * 60):
        # The second half is one look shortly after take-off on a long
        # flight, so the first airborne poster is not also the only one
        # for half an hour.
        return 15 * 60
    return 30 * 60


# -- deciding ---------------------------------------------------------------

def pick_instance(flights: list[dict], *, hint_dep: float | None,
                  origin: str | None, destination: str | None,
                  date: str | None, now: float) -> tuple[dict | None, str]:
    """Choose the dated flight this session is about.

    A flight number flies every day and FlightAware returns several days of
    it, sometimes two legs of it. With a departure time from the list, the
    nearest scheduled departure wins and must be within twelve hours (daily
    flights are a day apart, so a delay can never tip it onto the wrong
    day). With only a date, the flight must leave on that date by the
    departure airport's own calendar. With neither (a flight typed into the
    dashboard), the one in the air now wins, then the next to leave.
    """
    def sched(f: dict) -> float | None:
        return (flightaware.epoch(f.get("scheduled_out"))
                or flightaware.epoch(f.get("scheduled_off")))

    def code(f: dict, side: str) -> str:
        return str((f.get(side) or {}).get("code_iata") or "").upper()

    usable = [f for f in flights if f.get("fa_flight_id") and sched(f)
              and not f.get("position_only")]
    if not usable:
        return None, "FlightAware lists no flights for this number"

    def route_score(f: dict) -> int:
        score = 0
        if origin and code(f, "origin") == origin.upper():
            score += 1
        if destination and code(f, "destination") == destination.upper():
            score += 1
        return score

    best_route = max(route_score(f) for f in usable)
    pool = [f for f in usable if route_score(f) == best_route]
    wanted = sum(1 for x in (origin, destination) if x)
    route_note = ("" if best_route == wanted else
                  f"; route differs from the list ({origin}-{destination})")

    if hint_dep:
        best = min(pool, key=lambda f: abs(sched(f) - hint_dep))
        gap = abs(sched(best) - hint_dep)
        if gap > 12 * 3600:
            return None, (f"nearest listed departure is "
                          f"{gap / 3600:.0f}h from the expected time")
        return best, f"scheduled {gap / 60:.0f} min from the list's time" + route_note

    if date:
        def local_date(f: dict) -> str:
            tz = (f.get("origin") or {}).get("timezone")
            try:
                zone = ZoneInfo(tz) if tz else timezone.utc
            except (KeyError, ValueError):
                zone = timezone.utc
            return datetime.fromtimestamp(sched(f), zone).date().isoformat()
        same_day = [f for f in pool if local_date(f) == date]
        if not same_day:
            return None, f"no departure listed on {date}"
        best = min(same_day, key=sched)
        return best, f"departs on {date}" + route_note

    flying = [f for f in pool if f.get("actual_off") and not f.get("actual_on")
              and not f.get("cancelled")]
    if flying:
        return max(flying, key=sched), "in the air now"
    upcoming = [f for f in pool if sched(f) >= now - 3600
                and not f.get("actual_on") and not f.get("cancelled")]
    if upcoming:
        best = min(upcoming, key=sched)
        if sched(best) - now <= 24 * 3600:
            return best, "next departure"
    return None, "nothing flying now or leaving in the next 24 hours"


def apply_flight(s: Session, fa: dict, now: float) -> list[str]:
    """Fold one FlightAware flight record into the session. Returns the
    things worth writing in the event log: every change of substance."""
    notes: list[str] = []
    s.last_ok_at = now
    s.failures = 0

    def setv(attr: str, value: Any, say: str | None = None) -> None:
        if value in (None, "") or getattr(s, attr) == value:
            return
        old = getattr(s, attr)
        setattr(s, attr, value)
        if say:
            notes.append(f"{say}: {old} -> {value}" if old else f"{say}: {value}")

    setv("ident_iata", fa.get("ident_iata"))
    setv("ident_icao", fa.get("ident_icao") or fa.get("ident"))
    setv("airline_icao", fa.get("operator_icao") or fa.get("operator"))
    setv("registration", fa.get("registration"), "aircraft")
    setv("aircraft_type", fa.get("aircraft_type"), "type")
    setv("gate_origin", fa.get("gate_origin"), "departure gate")
    setv("terminal_origin", fa.get("terminal_origin"))
    setv("gate_destination", fa.get("gate_destination"), "arrival gate")
    setv("terminal_destination", fa.get("terminal_destination"))
    setv("fa_status", fa.get("status"), "status")
    if fa.get("route_distance"):
        s.route_km = round(float(fa["route_distance"]) * MILE_KM, 1)
    if fa.get("progress_percent") is not None:
        s.progress_percent = int(fa["progress_percent"])

    for side in ("origin", "destination"):
        ap = fa.get(side) or {}
        if not ap.get("code_iata") and not ap.get("code"):
            continue
        new = {"iata": ap.get("code_iata") or ap.get("code"),
               "city": ap.get("city"), "name": ap.get("name"),
               "tz": ap.get("timezone")}
        old = getattr(s, side)
        if old != new:
            if old and old.get("iata") != new["iata"]:
                notes.append(f"{side} changed: {old.get('iata')} -> {new['iata']}")
            setattr(s, side, new)

    for key in TIME_KEYS:
        kind, _, event = key.partition("_")
        value = flightaware.epoch(fa.get(f"{_FA_TIME[kind]}_{event}"))
        if value is None:
            continue
        old = s.times.get(key)
        if old is None or abs(old - value) >= 60:
            s.times[key] = value
            if kind == "act" or (old is not None and abs(old - value) >= 300):
                was = f" (was {_hm(old)})" if old is not None else ""
                notes.append(f"{key} {_hm(value)}{was}")

    if s.visible_from is None and s.dep_due:
        s.visible_from = s.dep_due - TAKEOVER_S

    if fa.get("cancelled") and not s.cancelled:
        s.cancelled = True
        notes.append("cancelled by the airline")
    if fa.get("diverted") and not s.diverted:
        s.diverted = True
        notes.append("diverted")

    off, on = s.t("act_off"), s.landed_at
    if on is not None and off is not None and on < off:
        # Never seen, but cheap to refuse: a landing before the take-off
        # would otherwise end the session on the spot.
        notes.append("ignored a landing time earlier than the take-off")
        on = None
    new_phase = LANDED if on is not None else AIRBORNE if off is not None \
        else SCHEDULED
    order = (SCHEDULED, AIRBORNE, LANDED)
    if order.index(new_phase) < order.index(s.phase):
        notes.append(f"FlightAware now reports {new_phase}; keeping {s.phase}")
    elif new_phase != s.phase:
        why = {AIRBORNE: f"took off {_hm(off)}",
               LANDED: f"landed {_hm(on)}"}[new_phase]
        notes.append(f"phase {s.phase} -> {new_phase}: {why}")
        s.phase = new_phase
        if new_phase == LANDED and off and on and fa.get("filed_ete") \
                and (on - off) < 0.5 * float(fa["filed_ete"]) \
                and not s.diverted:
            notes.append("warning: landed in under half the filed flight time")
    return notes


def apply_position(s: Session, pos: dict, now: float) -> list[str]:
    last = pos.get("last_position") or {}
    if last.get("latitude") is None or last.get("longitude") is None:
        return []
    alt = last.get("altitude")
    s.position = {
        "lat": float(last["latitude"]), "lon": float(last["longitude"]),
        "alt_ft": float(alt) * 100 if isinstance(alt, (int, float)) else None,
        "gs": float(last["groundspeed"])
        if isinstance(last.get("groundspeed"), (int, float)) else None,
        "heading": last.get("heading"),
        "change": last.get("altitude_change"),      # "C", "D" or "-"
        "ts": flightaware.epoch(last.get("timestamp")) or now,
    }
    s.last_position_at = now
    return []


def end_reason(s: Session, now: float) -> str | None:
    """Should this session be over? The reason, or None to carry on.

    These are the hard stops. Whatever else goes wrong (no data, a
    cancelled flight, an airline that never reports a landing) one of them
    is reached, so a session cannot outlive its flight by more than a few
    hours.
    """
    if s.cancelled:
        return "cancelled"
    if s.phase == LANDED:
        landed = s.landed_at or now
        return "landed" if now - landed >= HOLD_S else None
    if s.phase == AIRBORNE:
        due = s.arr_due
        if due and now - due > NEVER_LANDED_S:
            return "no landing reported 3h after it was due"
        return None
    # SCHEDULED
    arr = s.hint.get("arr")
    status = str(s.hint.get("status") or "")
    if not s.live(now) and arr and status in ("Arrived", "Landed") \
            and now - arr >= HOLD_S:
        return "landed (airline schedule; FlightAware silent)"
    due = s.off_due
    if s.fa_flight_id is None:
        # Measured from the arrival when the list has one: with no
        # FlightAware at all, a long-haul shown from the schedule must be
        # allowed to finish.
        if due and now - (arr or due) > NEVER_FOUND_S:
            return "FlightAware never listed it"
        if not due and now - s.created_at > UNDATED_S:
            return "FlightAware never listed it"
        return None
    if due and now - due > NEVER_LEFT_S:
        return "no take-off reported 24h after it was due"
    return None


def status_interval(s: Session, now: float) -> int:
    """Seconds between FlightAware status calls for this session.

    Each call costs money, so the cadence follows what can change: little
    while it waits at the gate or cruises, a lot around take-off and
    landing.
    """
    if s.fa_flight_id is None:
        # Not pinned yet. FlightAware lists a flight about two days ahead,
        # so a miss this close to departure is unusual: retry, but slowly.
        return 15 * 60 if s.lookups < 4 else 60 * 60
    if s.phase == LANDED:
        return 24 * 3600                       # nothing left to learn
    if s.phase == SCHEDULED:
        off = s.off_due
        if off and now >= off - 30 * 60:
            # Due any minute. A long delay with no revised estimate must
            # not turn into hours of five-minute calls.
            return 5 * 60 if now < off + 60 * 60 else 15 * 60
        return 20 * 60
    since_off = now - (s.t("act_off") or now)
    due = s.arr_due
    eta = due - now if due else None
    if since_off < 20 * 60:
        return 5 * 60
    if eta is None:
        return 15 * 60
    if eta < -60 * 60:
        return 15 * 60                         # long overdue: ease off
    if eta < 45 * 60:
        return 5 * 60
    if eta < 120 * 60:
        return 10 * 60
    return 30 * 60


POSITION_MIN_S = 10 * 60


def position_due(s: Session, now: float) -> bool:
    if s.phase != AIRBORNE or s.fa_flight_id is None:
        return False
    if s.last_position_at is None:
        return True
    return now - s.last_position_at >= max(POSITION_MIN_S,
                                           status_interval(s, now)) - 30


def _hm(epoch: float | None) -> str:
    if epoch is None:
        return "?"
    return time.strftime("%H:%MZ", time.gmtime(epoch))


# -- storage ----------------------------------------------------------------

class Store:
    """Sessions on disk. One writer (the renderer's engine); the web
    process only creates and removes whole sessions."""

    def __init__(self, data_dir: Path, echo: Callable[[str], None] | None = None):
        self.root = Path(data_dir) / "tracking"
        self.active_dir = self.root / "active"
        self.archive_dir = self.root / "archive"
        self.echo = echo

    def folder(self, key: str) -> Path:
        if not _KEY_RE.match(key):
            raise ValueError(f"bad session key {key!r}")
        return self.active_dir / key

    def load(self, key: str) -> Session | None:
        try:
            raw = json.loads((self.folder(key) / "state.json")
                             .read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError):
            return None
        known = {f.name for f in fields(Session)}
        try:
            return Session(**{k: v for k, v in raw.items() if k in known})
        except TypeError:
            return None

    def active(self) -> list[Session]:
        if not self.active_dir.is_dir():
            return []
        out = []
        for path in sorted(self.active_dir.iterdir()):
            session = self.load(path.name) if path.is_dir() else None
            if session is not None:
                out.append(session)
        return out

    def create(self, s: Session) -> None:
        self.folder(s.key).mkdir(parents=True, exist_ok=True)
        self.save(s)

    def save(self, s: Session) -> bool:
        """Write the state. Refuses when the session's folder is gone: it
        was stopped from the dashboard while this pass was working on it,
        and writing would bring it back."""
        folder = self.folder(s.key)
        if not folder.is_dir():
            return False
        tmp = folder / "state.tmp"
        tmp.write_text(json.dumps(asdict(s)), encoding="utf-8")
        os.replace(tmp, folder / "state.json")
        return True

    def raw_dir(self, s: Session) -> Path:
        return self.folder(s.key) / "raw"

    def event(self, s: Session, text: str, now: float | None = None) -> None:
        now = now or time.time()
        line = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
                "flight": s.label, "phase": s.phase, "event": text}
        try:
            folder = self.folder(s.key)
            if folder.is_dir():
                with (folder / "events.jsonl").open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(line) + "\n")
        except OSError:
            pass
        if self.echo:
            self.echo(f"tracking {s.label} [{s.key}]: {text}")

    def end(self, s: Session, reason: str, now: float | None = None) -> None:
        """Close a session and file it under archive/, events and raw
        answers included, so a flight can be examined long after."""
        now = now or time.time()
        s.ended_at, s.end_reason = now, reason
        self.event(s, f"ended: {reason}", now)
        self.save(s)
        folder = self.folder(s.key)
        if not folder.is_dir():
            return
        self.archive_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now))
        name = re.sub(r"[^A-Za-z0-9]", "", s.label) or "flight"
        os.replace(folder, self.archive_dir / f"{stamp}-{name}-{s.key}")
        self._prune()

    def _prune(self, keep: int = 60) -> None:
        old = sorted(p for p in self.archive_dir.iterdir() if p.is_dir())
        for path in old[:-keep]:
            shutil.rmtree(path, ignore_errors=True)

    def archived(self, limit: int = 10) -> list[Path]:
        if not self.archive_dir.is_dir():
            return []
        return sorted(p for p in self.archive_dir.iterdir()
                      if p.is_dir())[-limit:]


# -- the engine -------------------------------------------------------------

def row_key(row_id: int) -> str:
    return f"row{int(row_id)}"


def manual_key(tenant_id: str) -> str:
    return f"manual-{tenant_id}".lower()


def row_hint(row: dict) -> dict[str, Any]:
    """What a flight-list row contributes to a session."""
    from .schedule import arr_instant, dep_instant
    dep, arr = dep_instant(row), arr_instant(row)
    return {
        "dep": dep.timestamp() if dep else None,
        "arr": arr.timestamp() if arr else None,
        "date": row.get("date"),
        "origin": (row.get("origin") or "").upper() or None,
        "destination": (row.get("destination") or "").upper() or None,
        "origin_city": row.get("origin_city"),
        "destination_city": row.get("destination_city"),
        "status": row.get("airline_status"),
        "airline": row.get("airline_name"),
    }


class Engine:
    """Starts, advances and ends sessions. Runs in the renderer, once per
    pass, and is the only thing that talks to FlightAware about a flight
    in progress."""

    def __init__(self, store: Store, client: flightaware.Client,
                 registry=None):
        self.store = store
        self.client = client
        self.registry = registry

    # -- one pass ---------------------------------------------------------

    def run(self, now: float | None = None) -> None:
        now = now or time.time()
        if self.registry is not None:
            self._sync_rows(now)
        for session in self.store.active():
            try:
                self.step(session, now)
            except Exception as exc:        # one flight must not stop the rest
                self.store.event(session, f"error: {exc!r}", now)

    def _sync_rows(self, now: float) -> None:
        """Open a session for each listed flight whose time has come, keep
        the sessions' hints in step with the list, and close the ones whose
        row was removed."""
        rows: dict[int, dict] = {}
        for tenant in self.registry.tenants():
            for row in self.registry.flights_for(tenant["id"]):
                rows[row["id"]] = row
                key = row_key(row["id"])
                session = self.store.load(key)
                if session is not None:
                    hint = row_hint(row)
                    if hint != session.hint:
                        session.hint = hint
                        self.store.save(session)
                    if row["status"] != "tracking":
                        self.registry.flight_set_status(row["id"], "tracking")
                    continue
                if row["status"] == "tracking":
                    # Its session is gone without closing the row (a crash,
                    # a wiped data folder). It was flown; say so.
                    self.registry.flight_set_status(row["id"], "done")
                    continue
                self._maybe_open(tenant, row, now)
        for session in self.store.active():
            if session.row_id is not None and session.row_id not in rows:
                self.store.end(session, "removed from the flight list", now)

    def _maybe_open(self, tenant: dict, row: dict, now: float) -> None:
        hint = row_hint(row)
        cancelled = str(row.get("airline_status") or "").startswith("Cancel")
        dep, arr = hint["dep"], hint["arr"]
        try:
            today = datetime.now(ZoneInfo(tenant["tz"])).date()
        except (KeyError, ValueError):
            today = datetime.now().date()
        try:
            day = datetime.fromisoformat(row["date"]).date()
        except (TypeError, ValueError):
            return
        over = (now > (arr or dep) + NEVER_FOUND_S) if dep \
            else (today - day).days > 1
        if over:
            self.registry.flight_set_status(row["id"], "missed")
            return
        if cancelled:
            return
        if dep:
            due = now >= dep - TAKEOVER_S
            visible = dep - TAKEOVER_S
        else:
            # No departure time on the list: open quietly a day ahead and
            # let FlightAware supply the time. Frames stay on the board
            # until it does.
            due = (day - today).days <= 1
            visible = None
        if not due:
            return
        session = Session(key=row_key(row["id"]), flight_no=row["flight_no"],
                          owner=tenant["id"], created_at=now,
                          row_id=row["id"], visible_from=visible, hint=hint)
        self.store.create(session)
        self.registry.flight_set_status(row["id"], "tracking")
        when = f"departs {_hm(dep)}" if dep else f"dated {row['date']}, no time yet"
        self.store.event(session, f"opened from the flight list ({when})", now)

    # -- one session ------------------------------------------------------

    def step(self, s: Session, now: float) -> None:
        """Advance one session: ask FlightAware if it is time to, fold the
        answer in, and end the session if it is over."""
        due = (s.last_try_at is None
               or now - s.last_try_at >= status_interval(s, now) - 30)
        if due and self.client.enabled:
            s.last_try_at = now
            if s.fa_flight_id is None:
                self._pin(s, now)
            else:
                self._refresh(s, now)
        if position_due(s, now) and self.client.enabled:
            if self.client.essential_only():
                if s.position is not None or s.last_position_at is None:
                    self.store.event(
                        s, "positions paused: FlightAware budget nearly "
                           "spent this month", now)
                    s.position, s.last_position_at = None, now
            else:
                pos = self.client.position(s.fa_flight_id, flight=s.label,
                                           save_to=self.store.raw_dir(s))
                if pos is not None:
                    apply_position(s, pos, now)
                else:
                    s.last_position_at = now    # do not retry every pass
        reason = end_reason(s, now)
        if reason:
            self._finish(s, reason, now)
            return
        self.store.save(s)

    def _pin(self, s: Session, now: float) -> None:
        ident = unpad_callsign(s.flight_no) or s.flight_no
        dep = s.hint.get("dep")
        if dep:
            start, end = dep - 12 * 3600, dep + 12 * 3600
        elif s.hint.get("date"):
            day = datetime.fromisoformat(s.hint["date"]).replace(
                tzinfo=timezone.utc).timestamp()
            start, end = day - 14 * 3600, day + 38 * 3600
        else:
            start, end = now - 20 * 3600, now + 24 * 3600
        end = min(end, now + 47 * 3600)       # FlightAware's own limit
        start = max(start, now - 9 * 86400)
        s.lookups += 1
        found = self.client.lookup(ident, start, end, flight=s.label,
                                   save_to=self.store.raw_dir(s))
        if found is None:
            s.failures += 1
            self.store.event(s, "FlightAware lookup failed "
                                f"(attempt {s.lookups}); see the API log", now)
            return
        pick, why = pick_instance(
            found, hint_dep=dep, origin=s.hint.get("origin"),
            destination=s.hint.get("destination"),
            date=None if dep else s.hint.get("date"), now=now)
        if pick is None:
            self.store.event(s, f"not pinned: {why} "
                                f"({len(found)} candidates)", now)
            return
        s.fa_flight_id = pick["fa_flight_id"]
        self.store.event(s, f"pinned to {s.fa_flight_id}: {why}", now)
        for note in apply_flight(s, pick, now):
            self.store.event(s, note, now)

    def _refresh(self, s: Session, now: float) -> None:
        fa = self.client.flight(s.fa_flight_id, flight=s.label,
                                save_to=self.store.raw_dir(s))
        if not fa:
            s.failures += 1
            if s.failures in (1, 3, 10):
                what = ("FlightAware no longer lists this flight id"
                        if fa == {} else "FlightAware call failed")
                self.store.event(s, f"{what} ({s.failures} in a row); "
                                    "carrying on from the schedule", now)
            return
        for note in apply_flight(s, fa, now):
            self.store.event(s, note, now)

    def _finish(self, s: Session, reason: str, now: float) -> None:
        if self.registry is not None and s.row_id is not None:
            flown = s.phase != SCHEDULED or reason.startswith("landed")
            self.registry.flight_set_status(
                s.row_id, "done" if flown else "missed")
            if flown:
                self._write_back(s)
        self.store.end(s, reason, now)

    def _write_back(self, s: Session) -> None:
        """Leave the finished flight's real tail and status on its row."""
        fields_: dict[str, Any] = {}
        if s.registration:
            fields_["registration"] = s.registration
        if s.landed_at:
            fields_["airline_status"] = "Arrived"
        if fields_:
            self.registry.flight_refresh(s.row_id, fields_, time.time())

    # -- started and stopped by people ------------------------------------

    def start_manual(self, tenant_id: str, flight_no: str,
                     now: float | None = None) -> tuple[Session | None, str]:
        """Track a flight typed into the dashboard, on that tenant's frame
        only. Pinned before the session exists, so a number FlightAware
        does not know never reaches a frame."""
        now = now or time.time()
        ident = (flight_no or "").strip().upper().replace(" ", "")
        if not _IDENT_RE.match(ident):
            return None, "Enter a flight number, for example BA117."
        if not self.client.enabled:
            return None, "Live tracking needs a FlightAware API key."
        ident = unpad_callsign(ident) or ident
        key = manual_key(tenant_id)
        old = self.store.load(key)
        if old is not None:
            self.store.end(old, f"replaced by {ident}", now)
        found = self.client.lookup(ident, now - 20 * 3600, now + 24 * 3600,
                                   flight=ident)
        if found is None:
            return None, ("FlightAware could not be reached (or this "
                          "month's budget is spent). Try again shortly.")
        pick, why = pick_instance(found, hint_dep=None, origin=None,
                                  destination=None, date=None, now=now)
        if pick is None:
            return None, f"{ident}: {why}."
        s = Session(key=key, flight_no=ident, owner=tenant_id, created_at=now,
                    manual=True, visible_from=now, last_try_at=now, lookups=1,
                    fa_flight_id=pick["fa_flight_id"])
        self.store.create(s)
        self.store.event(s, f"started by hand; pinned to "
                            f"{s.fa_flight_id}: {why}", now)
        for note in apply_flight(s, pick, now):
            self.store.event(s, note, now)
        self.store.save(s)
        o, d = s.place("origin")["iata"], s.place("destination")["iata"]
        return s, f"Tracking {s.label}: {o} to {d}."

    def stop(self, key: str, reason: str,
             now: float | None = None) -> bool:
        s = self.store.load(key)
        if s is None:
            return False
        self._finish(s, reason, now or time.time())
        return True


# -- which session a frame shows ---------------------------------------------

def for_tenant(store: Store, registry, tenant: dict,
               now: float | None = None) -> Session | None:
    """The session this tenant's frames should show now, or None.

    A flight typed into this tenant's dashboard comes first. Otherwise the
    flights on the list this tenant shows (its own, or the one it follows):
    one that is in the air beats one that is waiting or has landed, so a
    connection takes over the moment it leaves even if the previous leg is
    still in its half hour on the glass.
    """
    now = now or time.time()
    manual = store.load(manual_key(tenant["id"]))
    if manual is not None:
        return manual
    found = []
    for row in registry.flights_for(tenant["id"], resolve_follow=True):
        s = store.load(row_key(row["id"]))
        if s is None or s.visible_from is None or now < s.visible_from:
            continue
        found.append(s)
    if not found:
        return None
    flying = [s for s in found if s.view(now).phase == AIRBORNE]
    pool = flying or found
    return min(pool, key=lambda s: s.dep_due or s.created_at)


def next_takeover(registry, tenant: dict, now: float | None = None) -> float | None:
    """When the next listed flight takes this tenant's glass: a moment
    still ahead, or one already due whose session the renderer has not
    opened yet. Lets a sleeping frame wake for a flight at night."""
    from .schedule import dep_instant
    now = now or time.time()
    best = None
    for row in registry.flights_for(tenant["id"], resolve_follow=True):
        if row["status"] != "upcoming":
            continue
        if str(row.get("airline_status") or "").startswith("Cancel"):
            continue
        dep = dep_instant(row)
        if dep is None or now > dep.timestamp() + NEVER_FOUND_S:
            continue
        at = dep.timestamp() - TAKEOVER_S
        if best is None or at < best:
            best = at
    return best
