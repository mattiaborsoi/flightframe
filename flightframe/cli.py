"""Command line: run the service, and look inside it.

    python -m flightframe.cli serve
    python -m flightframe.cli run-renderer --loop 180
    python -m flightframe.cli tracking            # flights being followed, and why
    python -m flightframe.cli api                 # API calls, cost and errors
    python -m flightframe.cli track <tenant> BA117
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from . import apilog, canvas as canvas_mod, flightaware, tracking
from .registry import Registry
from . import config, shapes as shapes_mod, sources
from .render import NAMES as DESIGN_NAMES
from .render import flight as flight_design
from .web import serve

DESIGNS = DESIGN_NAMES


def _shapes(settings):
    """The airframe outline library, shared by every remaining design."""
    return shapes_mod.Library(settings.cache_dir, settings.user_agent)


def _engine(app, registry=None, echo=None) -> tracking.Engine:
    """The tracker, wired to this deployment's data folder and API key."""
    store = tracking.Store(app.data_dir, echo=echo)
    client = flightaware.Client(app.flightaware_key, app.data_dir,
                                app.user_agent, cap_usd=app.flightaware_cap_usd)
    return tracking.Engine(store, client, registry)


def _posters(settings) -> dict:
    """The modules that draw this tenant's posters: the redesign for a
    frame that has been switched to it, the posters as they were for every
    other frame. `new` says which, because only the redesign takes the
    route's coordinates and the frame's units."""
    from . import display
    from .render import (charge, charge_classic, flight_classic, next,
                         next_classic)
    if display.Selection(settings.data_dir).style() == "swiss":
        return {"flight": flight_design, "next": next, "charge": charge,
                "new": True}
    return {"flight": flight_classic, "next": next_classic,
            "charge": charge_classic, "new": False}


def _render_flight(session, registry, tenant, settings, lib) -> None:
    """Draw the tracked-flight poster for one tenant, or remove the stale
    one when nothing is tracked. Otherwise the last flight lingers in the
    gallery for as long as the files sit there."""
    if session is None:
        for suffix in (".png", ".bin", ".svg"):
            (settings.out_dir / f"flight{suffix}").unlink(missing_ok=True)
        return
    lang = tenant.get("lang") or "en"
    try:
        now = datetime.now(ZoneInfo(tenant["tz"]))
    except (KeyError, ValueError):
        now = datetime.now().astimezone()
    posters = _posters(settings)
    line = posters["flight"].schedule_line(session, tenant["tz"], lang)
    coords = None
    if session.row_id is not None:
        for row in registry.flights_for(tenant["id"], resolve_follow=True):
            if row["id"] != session.row_id:
                continue
            if line is None:
                # FlightAware has not answered yet: the list's own times
                # will do.
                line = _schedule_line(row, tenant)
            # The dated schedule knows where both airports are; the map
            # falls back to its own small table when it does not.
            coords = tuple(
                (row[f"{side}_lat"], row[f"{side}_lon"])
                if row.get(f"{side}_lat") is not None
                and row.get(f"{side}_lon") is not None else None
                for side in ("origin", "destination"))
            break
    c = posters["flight"].render(
        session, label=settings.label, shapes=lib, units=settings.units,
        now=now, footnote=_next_flight_line(registry, tenant, session,
                                            posters["next"]),
        schedule_line=line, lang=lang,
        **({"coords": coords} if posters["new"] else {}))
    canvas_mod.render(c, settings.out_dir, "flight")


def cmd_track(args) -> int:
    """Follow a flight on one tenant's frame, by hand. For checking the
    tracker against a real flight without touching anyone's flight list:
    only that tenant's frame shows it."""
    app = config.load_app()
    registry = Registry(app.registry_path)
    if registry.tenant(args.tenant) is None:
        print(f"no such tenant: {args.tenant}", file=sys.stderr)
        return 2
    engine = _engine(app, echo=print)
    if args.flight.lower() in ("off", "none", "stop", "clear"):
        ok = engine.stop(tracking.manual_key(args.tenant),
                         "stopped from the command line")
        print("tracking stopped" if ok else "nothing was being tracked")
        return 0
    session, message = engine.start_manual(args.tenant, args.flight)
    print(message)
    return 0 if session is not None else 1


def cmd_tracking(args) -> int:
    """What is being followed right now, what the frames would show, and
    the trail of decisions behind it."""
    app = config.load_app()
    store = tracking.Store(app.data_dir)
    now = time.time()

    def stamp(epoch):
        return time.strftime("%d %b %H:%MZ", time.gmtime(epoch)) if epoch else "?"

    def show(session, folder: Path) -> None:
        view = session.view(now)
        o, d = session.place("origin"), session.place("destination")
        print(f"{session.label}  {o.get('iata') or '???'}-{d.get('iata') or '???'}"
              f"  [{session.key}]  {session.fa_flight_id or 'not pinned'}")
        bits = [view.phase + (" (estimated)" if view.estimated else "")]
        if view.progress is not None:
            bits.append(f"{view.progress * 100:.0f}%")
        if view.eta_minutes is not None:
            bits.append(f"{view.eta_minutes:.0f} min to go")
        bits.append(f"frame every {view.panel_interval_s // 60} min")
        print("  " + " · ".join(bits))
        print(f"  aircraft {session.registration or '?'} "
              f"{session.aircraft_type or ''}  status {session.fa_status or '?'}")
        print(f"  gate out {stamp(session.first('act_out', 'est_out', 'sched_out'))}"
              f"  off {stamp(session.first('act_off', 'est_off', 'sched_off'))}"
              f"  on {stamp(session.first('act_on', 'est_on', 'sched_on'))}"
              f"  last answer {stamp(session.last_ok_at)}")
        if session.ended_at:
            print(f"  ended {stamp(session.ended_at)}: {session.end_reason}")
        try:
            lines = (folder / "events.jsonl").read_text().splitlines()
        except OSError:
            lines = []
        for raw in lines[-args.events:] if args.events else []:
            try:
                e = json.loads(raw)
                print(f"    {e['at'][5:16].replace('T', ' ')}  {e['event']}")
            except (json.JSONDecodeError, KeyError):
                continue
        print()

    active = store.active()
    if args.archive:
        for folder in store.archived(args.archive):
            try:
                raw = json.loads((folder / "state.json").read_text())
                known = {f for f in tracking.Session.__dataclass_fields__}
                show(tracking.Session(**{k: v for k, v in raw.items()
                                         if k in known}), folder)
            except (OSError, json.JSONDecodeError, TypeError):
                print(f"{folder.name}: unreadable\n")
        return 0
    if not active:
        print("nothing is being tracked")
    for session in active:
        show(session, store.folder(session.key))
    return 0


def cmd_api(args) -> int:
    """API calls this month: how many, what they cost, what failed."""
    app = config.load_app()
    usage = apilog.usage(app.data_dir)
    if not usage:
        print("no API calls recorded yet")
    for month in sorted(usage):
        total = sum(row["cost"] for row in usage[month].values())
        print(f"{month}   total ${total:.3f}")
        for key in sorted(usage[month]):
            row = usage[month][key]
            failed = f"  {row['failed']} failed" if row["failed"] else ""
            print(f"  {key:24} {row['calls']:5} calls  ${row['cost']:.3f}{failed}")
            if row.get("last_error"):
                print(f"      last error: {row['last_error'][:150]}")
    cap = app.flightaware_cap_usd
    spent = apilog.month_cost(app.data_dir, flightaware.SERVICE)
    print(f"FlightAware this month: ${spent:.3f} of a ${cap:.2f} cap"
          + ("" if app.flightaware_key else "   (no API key set)"))
    rows = apilog.recent(app.data_dir, args.calls, errors_only=args.errors)
    if rows:
        print("\nrecent calls" + (" (failures only)" if args.errors else "") + ":")
    for row in rows:
        print(f"  {row['at'][5:16].replace('T', ' ')}  {row['service']}:{row['op']:9}"
              f" {str(row['status']):6} {row['ms']:5} ms  ${row['cost']:.3f}"
              f"  {row.get('flight') or ''}  {row.get('error') or ''}"[:200])
    return 0


def cmd_serve(args, settings=None) -> int:
    app = config.load_app()
    serve(app, Registry(app.registry_path), args.host, args.port)
    return 0


# -- multi-tenant service loops -------------------------------------------

def cmd_firmware(args) -> int:
    """Stage frame firmware and choose which frames take it over the air.

    Updates are opt-in per frame. A frame that is not opted in keeps getting
    "firmware": null whatever the store holds, so staging an image can never
    reach a frame that nobody can walk up to with a cable.
    """
    from . import firmware as firmware_mod
    app = config.load_app()
    store = firmware_mod.Store(app.data_dir)
    registry = Registry(app.registry_path)
    if args.action == "add":
        if not args.arg:
            print("usage: firmware add <image.bin>", file=sys.stderr)
            return 2
        try:
            info = store.add(Path(args.arg))
        except ValueError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 1
        print(f"stored {info['version']}  sha256 {info['sha256'][:16]}…  "
              f"{info['size']:,} bytes")
        return 0
    if args.action == "remove":
        ok = store.remove(args.arg or "")
        print("removed" if ok else "no such version")
        return 0 if ok else 1
    if args.action == "auto":
        if not (args.arg and args.state):
            print("usage: firmware auto <mac> on|off", file=sys.stderr)
            return 2
        ok = registry.device_set_fw_auto(args.arg, args.state == "on")
        print(f"{args.arg}: automatic updates {args.state}" if ok
              else "no such frame")
        return 0 if ok else 1
    latest = store.latest()
    print("images:")
    for image in store.images():
        mark = "  <- latest" if image == latest else ""
        print(f"  {image['version']:>9}  {image['sha256'][:16]}…  "
              f"{image['size']:,} B{mark}")
    print("frames:")
    for d in registry.devices_all():
        print(f"  {d['mac']}  {d['tenant_id']:9}  running {d['fw_version'] or '?':>7}"
              f"  auto-update {'ON' if d.get('fw_auto') else 'off'}")
    return 0


def cmd_run_renderer(args) -> int:
    """The service loop: advance every tracked flight, then draw every
    active tenant's posters."""
    from . import schedule as schedule_mod
    app = config.load_app()
    registry = Registry(app.registry_path)
    engine = _engine(app, registry,
                     echo=lambda line: print(line, flush=True))
    store = engine.store
    if not app.flightaware_key:
        print("no FLIGHTAWARE_API_KEY: flights will be shown from the "
              "airline schedule only", flush=True)
    showing: dict[str, str] = {}      # tenant -> what its frame shows, for the log

    def followed_live(row) -> bool:
        session = store.load(tracking.row_key(row["id"]))
        return session is not None and session.live(time.time())

    while True:
        started = time.time()
        try:
            engine.run()
        except Exception as exc:         # tracking must not stop the posters
            print(f"tracking pass failed: {exc!r}", file=sys.stderr, flush=True)
        for tenant in registry.tenants():
            settings = config.for_tenant(app, tenant)
            try:
                schedule_mod.refresh_due(registry, tenant["id"],
                                         app.schedule_api_key,
                                         settings.cache_dir,
                                         settings.user_agent,
                                         provider=app.schedule_provider,
                                         data_dir=app.data_dir,
                                         skip=followed_live)
                session = tracking.for_tenant(store, registry, tenant)
                _render_flight(session, registry, tenant, settings,
                               _shapes(settings))
                now_showing = "the travel board" if session is None else (
                    f"{session.label} ({session.view(time.time()).phase})")
                if showing.get(tenant["id"]) != now_showing:
                    showing[tenant["id"]] = now_showing
                    print(f"frame[{tenant['id']}]: showing {now_showing}",
                          flush=True)
                # The charge poster: cheap, and canvas.render skips the write
                # (and therefore the frame skips the blit) when unchanged.
                canvas_mod.render(
                    _posters(settings)["charge"].render(
                        label=settings.label,
                        lang=tenant.get("lang") or "en"),
                    settings.out_dir, "charge")
                _render_next(registry, tenant, settings)
            except Exception as exc:     # one tenant must not kill the rest
                print(f"render[{tenant['id']}] failed: {exc!r}",
                      file=sys.stderr, flush=True)
        if not args.loop:
            return 0
        try:
            time.sleep(max(1.0, args.loop - (time.time() - started)))
        except KeyboardInterrupt:
            return 0


# -- admin ------------------------------------------------------------------

def _schedule_line(row, tenant) -> str | None:
    """"TPA 12:31 – PHL 15:16 · in Italia 18:31 – 21:16": the airports'
    own clocks first, the viewer's second. Needs the stored per-airport
    UTC offsets; without them only the airport clocks are shown."""
    from datetime import datetime as _dt, timedelta, timezone as _tz
    from zoneinfo import ZoneInfo
    if not (row.get("dep_time") and row.get("arr_time")):
        return None
    left = (f"{(row.get('origin') or '').upper()} {row['dep_time']} – "
            f"{(row.get('destination') or '').upper()} {row['arr_time']}")
    if row.get("dep_offset_min") is None or row.get("arr_offset_min") is None:
        return left
    try:
        tz = ZoneInfo(tenant["tz"])
        day = _dt.fromisoformat(row["date"])
        def local(hhmm, off, plus_days=0):
            t = day.replace(hour=int(hhmm[:2]), minute=int(hhmm[3:5]),
                            tzinfo=_tz(timedelta(minutes=off)))
            return (t + timedelta(days=plus_days)).astimezone(tz)
        dep = local(row["dep_time"], row["dep_offset_min"])
        arr = local(row["arr_time"], row["arr_offset_min"],
                    row.get("arr_day_offset") or 0)
        where = ("in Italia" if (tenant.get("lang") or "en") == "it"
                 else tz.key.rsplit("/", 1)[-1].replace("_", " "))
        return (f"{left}   ·   {where} {dep:%H:%M} – {arr:%H:%M}"
                + (" +1" if arr.date() > dep.date() else ""))
    except Exception:
        return left


def _next_flight_line(registry, tenant, session, board) -> tuple | None:
    """"Next: Milan -> Copenhagen · SK1516 · 19/Nov/2026" for the tracked
    poster's footer — the row after the one being flown, connections first.
    Worded by `board`, the tenant's own travel board, so the two agree."""
    _date_str, _row_route = board._date_str, board._row_route
    from datetime import date as _date
    rows = [r for r in registry.flights_for(tenant["id"], resolve_follow=True)
            if r["status"] == "upcoming" and r["id"] != session.row_id]
    if not rows:
        return None
    row = rows[0]
    lang = tenant.get("lang") or "en"
    word = "Poi" if lang == "it" else "Next"
    d = _date.fromisoformat(row["date"])
    detail = [row["flight_no"], _date_str(d, lang)]
    if row.get("dep_time"):
        detail.append(row["dep_time"])
    return (word, _row_route(row), " · ".join(detail))


def _render_next(registry, tenant, settings) -> None:
    """The travel board, rendered from the (possibly followed) flight list."""
    posters = _posters(settings)
    flights = registry.flights_for(tenant["id"], resolve_follow=True)
    _attach_cities(flights, settings)
    followed = tenant.get("follows_flights_of")
    owner = registry.tenant(followed) if followed else tenant
    lib = shapes_mod.Library(settings.cache_dir, settings.user_agent)
    c = posters["next"].render(
        flights, name=(owner or tenant)["name"],
        lang=tenant.get("lang") or "en", shapes=lib,
        **({"units": settings.units} if posters["new"] else {}))
    canvas_mod.render(c, settings.out_dir, "next")


def _attach_cities(flights: list[dict], settings) -> None:
    """Resolve airport codes to city names ("VCE" -> "Venice") from the
    route cache, so the board can print "Venice–VCE" instead of a bare
    code. The lookup is keyed by flight number and matched back by IATA:
    a refreshed row whose route no longer agrees with the cache simply
    keeps the bare code rather than borrowing the wrong city."""
    try:
        enr = sources.Enricher(settings.cache_dir, settings.user_agent)
        for row in flights:
            route = enr.route(row["flight_no"]) or {}
            airline = route.get("airline") or {}
            if airline.get("icao"):
                row["airline_icao"] = airline["icao"]
                row["airline_name"] = airline.get("name")
            for side in ("origin", "destination"):
                if row.get(f"{side}_city"):
                    continue          # the schedule API's own city wins
                ap = route.get(side) or {}
                code = (row.get(side) or "").upper()
                if code and ap.get("iata_code") == code and ap.get("municipality"):
                    row[f"{side}_city"] = ap["municipality"]
        enr.save()
    except Exception:
        pass                      # city names are a bonus, never a failure


def cmd_tenant(args) -> int:
    app = config.load_app()
    registry = Registry(app.registry_path)
    if args.action != "list" and not args.id:
        print("tenant id required", file=sys.stderr)
        return 2
    if args.action == "add":
        extra = {"lang": args.lang} if args.lang else {}
        row = registry.tenant_add(args.id, args.name or args.id,
                                  args.lat, args.lon, args.label, **extra)
        if args.follows:
            registry.tenant_admin_update(args.id,
                                         {"follows_flights_of": args.follows})
        print(f"tenant {row['id']} created"
              + (f" (follows {args.follows})" if args.follows else ""))
        print(f"provisioning secret: {row['provision_secret']}")
    elif args.action == "list":
        for t in registry.tenants(status=None):
            print(f"{t['id']:12} {t['status']:9} {t['label']:24} "
                  f"{t['name']}")
    elif args.action == "disable":
        registry.tenant_set_status(args.id, "disabled")
        print(f"tenant {args.id} disabled (frames get 503, humans locked out)")
    elif args.action == "enable":
        registry.tenant_set_status(args.id, "active")
        print(f"tenant {args.id} enabled")
    elif args.action == "rotate-secret":
        print(f"new secret: {registry.tenant_rotate_secret(args.id)}")
    elif args.action == "style":
        from . import display
        tenant = registry.tenant(args.id)
        if not tenant:
            print(f"no tenant {args.id}", file=sys.stderr)
            return 1
        chosen = display.Selection(app.tenant_data(args.id))
        if args.style:
            ok, said = chosen.set_style(args.style)
            print(said, file=sys.stdout if ok else sys.stderr)
            if not ok:
                return 2
        print(f"tenant {args.id}: {chosen.style()} posters")
    return 0


def cmd_user(args) -> int:
    import getpass
    from . import auth as auth_mod
    app = config.load_app()
    registry = Registry(app.registry_path)
    password = getpass.getpass(f"password for {args.email}: ")
    registry.user_add(args.tenant, args.email,
                      auth_mod.hash_password(password), args.admin)
    print(f"user {args.email} -> tenant {args.tenant}"
          f"{' (admin)' if args.admin else ''}")
    return 0


def cmd_migrate_legacy(args) -> int:
    """Fold a single-tenant deployment into tenant #1 of the registry.

    Reads the legacy .env for the location, moves the three state files, and
    preserves the existing device token so the frame keeps polling before it
    is re-provisioned against the cloud."""
    import hashlib as _hl
    import json as _json
    import shutil
    legacy = config.load()
    app = config.load_app()
    registry = Registry(app.registry_path)
    if registry.tenant(args.id):
        print(f"tenant {args.id} already exists — refusing", file=sys.stderr)
        return 1
    row = registry.tenant_add(
        args.id, args.name, legacy.lat, legacy.lon, legacy.label,
        units=legacy.units_name,
        refresh_minutes=legacy.refresh_minutes,
        awake_from=f"{legacy.awake_from:%H:%M}",
        awake_until=f"{legacy.awake_until:%H:%M}")
    dest = app.tenant_data(args.id)
    for name in ("display.json",):
        src = legacy.data_dir / name
        if src.exists() and not (dest / name).exists():
            shutil.copy2(src, dest / name)
            print(f"moved {name}")
    out_dest = app.tenant_out(args.id)
    for p in legacy.out_dir.glob("*.*"):
        if p.is_file() and not (out_dest / p.name).exists():
            shutil.copy2(p, out_dest / p.name)
    devices = legacy.data_dir / "devices.json"
    if devices.exists():
        for token, rec in _json.loads(devices.read_text()).items():
            with registry._db() as db:
                db.execute(
                    "INSERT OR IGNORE INTO devices (tenant_id, mac,"
                    " token_hash, hw_rev, first_seen, last_setup)"
                    " VALUES (?,?,?,?,?,?)",
                    (args.id, rec.get("mac", "unknown"),
                     _hl.sha256(token.encode()).hexdigest(),
                     rec.get("hw_rev"), rec.get("first_seen"),
                     rec.get("last_setup")))
            print(f"imported device {rec.get('mac')} (token preserved)")
    print(f"tenant {args.id} ready; provisioning secret: "
          f"{row['provision_secret']}")
    return 0


def cmd_where(args, settings) -> int:
    flag = "  (PUBLIC DEFAULT — set HOME_LAT/HOME_LON in .env)" \
        if settings.is_default_location else ""
    print(f"{settings.label}: {settings.lat}, {settings.lon}{flag}")
    print(f"refresh {settings.refresh_minutes} min "
          f"· awake {settings.awake_from:%H:%M}–{settings.awake_until:%H:%M}")
    print(f"data {settings.data_dir}\nout  {settings.out_dir}\ncache {settings.cache_dir}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="flightframe")
    sub = p.add_subparsers(dest="cmd", required=True)

    tr = sub.add_parser("track", help="follow a flight on one tenant's "
                                      "frame by hand, or 'off' to stop")
    tr.add_argument("tenant", help="tenant id whose frame shows it")
    tr.add_argument("flight", help="flight number as printed, e.g. BA117")
    tr.set_defaults(fn2=cmd_track)

    tk = sub.add_parser("tracking", help="flights being followed, what the "
                                         "frames show, and the decision log")
    tk.add_argument("--events", type=int, default=12, metavar="N",
                    help="log lines to show per flight (default 12)")
    tk.add_argument("--archive", type=int, default=0, metavar="N",
                    help="show the last N finished flights instead")
    tk.set_defaults(fn2=cmd_tracking)

    ap = sub.add_parser("api", help="API calls: counts, cost, failures")
    ap.add_argument("--calls", type=int, default=15, metavar="N",
                    help="recent calls to list (default 15)")
    ap.add_argument("--errors", action="store_true",
                    help="list only the calls that failed")
    ap.set_defaults(fn2=cmd_api)

    sv = sub.add_parser("serve", help="multi-tenant dashboard + device API")
    sv.add_argument("--port", type=int, default=8080)
    sv.add_argument("--host", default="0.0.0.0",
                    help="0.0.0.0 exposes it to your network; 127.0.0.1 keeps it local")
    sv.set_defaults(fn2=cmd_serve)

    wh = sub.add_parser("where", help="show the configured location and paths")
    wh.set_defaults(fn=cmd_where)

    rr = sub.add_parser("run-renderer",
                        help="render every active tenant's posters")
    rr.add_argument("--loop", type=int, default=0, metavar="SECONDS")
    rr.set_defaults(fn2=cmd_run_renderer)

    fw = sub.add_parser("firmware", help="over-the-air frame firmware")
    fw.add_argument("action", choices=("add", "list", "remove", "auto"))
    fw.add_argument("arg", nargs="?",
                    help="add: image path; remove: version; auto: frame MAC")
    fw.add_argument("state", nargs="?", choices=("on", "off"),
                    help="auto: opt the frame in or out")
    fw.set_defaults(fn2=cmd_firmware)

    tn = sub.add_parser("tenant", help="manage tenants")
    tn.add_argument("action", choices=("add", "list", "disable", "enable",
                                       "rotate-secret", "style"))
    tn.add_argument("id", nargs="?", help="tenant id (slug)")
    tn.add_argument("style", nargs="?", choices=("classic", "swiss"),
                    help="style: which drawing of the posters the "
                         "tenant's frame gets (omit to see it)")
    tn.add_argument("--name", help="display name (share pages)")
    tn.add_argument("--lat", type=float, default=51.5154)
    tn.add_argument("--lon", type=float, default=-0.1410)
    tn.add_argument("--label", default="Oxford Circus")
    tn.add_argument("--lang", default=None, choices=("en", "it"),
                    help="dashboard/poster language for this tenant")
    tn.add_argument("--follows", default=None, metavar="TENANT",
                    help="frame shows TENANT's upcoming flights (family mode)")
    tn.set_defaults(fn2=cmd_tenant)

    us = sub.add_parser("user", help="create a dashboard login")
    us.add_argument("action", choices=("add",))
    us.add_argument("tenant"), us.add_argument("email")
    us.add_argument("--admin", action="store_true")
    us.set_defaults(fn2=cmd_user)

    mg = sub.add_parser("migrate-legacy",
                        help="fold a single-tenant deployment into the registry")
    mg.add_argument("--id", default="t1")
    mg.add_argument("--name", default="Mattia")
    mg.set_defaults(fn2=cmd_migrate_legacy)

    args = p.parse_args(argv)
    if hasattr(args, "fn2"):
        return args.fn2(args)
    return args.fn(args, config.load())


if __name__ == "__main__":
    raise SystemExit(main())
