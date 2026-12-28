# flightframe

A cloud service that puts the flights you are actually taking on a
six-colour e-ink frame. You give it flight numbers and dates; it fills in
the rest, draws a travel board of what is coming up, and follows each
flight live from two hours before departure until half an hour after it
lands. A battery-powered ESP32 frame wakes every few minutes, downloads
the latest 1200×1600 poster, and goes back to sleep.

It was built so that a frame in someone else's house (a parent's, say) can
show where you are flying next and, on the day, where you are.

| | | |
|:---:|:---:|:---:|
| ![Flying next](docs/posters/next-en.png) | ![Tracked flight](docs/posters/flight-airborne-en.png) | ![Low battery](docs/posters/charge-en.png) |
| **Flying next**: the next flight with its route map and countdown, and the ones after it | **Tracked flight**: the one in the air right now, followed to the gate | **Low battery**: a dying frame explains itself |

Every state of every poster, in both languages, is in
[`docs/posters/`](docs/posters/).

## What it does

- **Travel board.** The next flight as a boarding pass: countdown, route
  map, times, aircraft, and terminal and gate once they are published.
  Up to five flights keep the map; a longer list becomes a timetable.
- **Live tracking.** One flight is one tracking session, shared by every
  frame that shows that list. FlightAware is the source of truth for
  whether it has left, where it is and when it lands. Without a key (or
  once the monthly spending cap is reached) the poster falls back to the
  airline schedule and says its progress is an estimate.
- **Fills itself in.** A flight number and a date are enough: route,
  cities, times, aircraft, terminal and delays come from the flight-data
  APIs, and red-eyes are followed across midnight.
- **Households.** Each household ("tenant") has its own frames, location,
  units, refresh cadence, awake hours, timezone and language (English or
  Italian) behind an invite-only login. A household can follow another's
  flight list, which is how a family frame shows the traveller's flights.
- **Kind to the battery.** A poster is rewritten only when its pixels
  change, and the frame repaints only when the image it is offered has
  changed. Outside its awake hours it sleeps on its last poster.
- **Firmware over the air**, opt-in per frame.

## The dashboard

![Dashboard](docs/dashboard/desktop-tracking-light.jpg)

A preview of what is on the frame, the flight list, a box to track any
flight by hand, and the frame's settings. Light and dark, phone and
desktop, and installable to an iOS home screen. More screenshots in
[`docs/dashboard/`](docs/dashboard/).

## Layout

    flightframe/         server: tracker, renderers, dashboard, device API
      render/            the three posters and the route map
      web.py, pages.py   the dashboard and sign-in page (stdlib HTTP server)
      tracking.py        one session per flight, on FlightAware
    firmware/            the ESP32 frame firmware (a fork, Apache-2.0: see
                         firmware/NOTICE; separate licence from the rest)
    tools/
      provision/         one-time BLE provisioning of a frame (Wi-Fi + server)
      preview_posters.py every poster state as a PNG, from made-up data
      simulate_frame.py  protocol conformance check, no hardware needed
      build_land.py      rebuilds the map's coastlines from Natural Earth
      build_borders.py   and its country borders
      backup.sh          nightly backup of the data folder
    docs/                sample posters and dashboard screenshots
    caddy/               TLS termination for cloud deployment
    tests/               offline test suite

## Run (development)

    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    cp .env.example .env
    .venv/bin/python -m flightframe.cli tenant add t1 --name You \
        --lat 51.5154 --lon -0.1410 --label "Oxford Circus"
    .venv/bin/python -m flightframe.cli user add t1 you@example.com
    .venv/bin/python -m flightframe.cli serve --host 127.0.0.1

Then in another terminal:

    .venv/bin/python -m flightframe.cli run-renderer --loop 180

Open http://localhost:8080, sign in, and add a flight. `tenant add` takes
`--lang it` for an Italian household and `--follows <tenant>` for a frame
that shows another household's flights.

To see the posters without a server, an API key or a frame:

    PYTHONPATH=. .venv/bin/python tools/preview_posters.py out/preview

The posters are set in Barlow Condensed, Inter and IBM Plex Mono. The
Dockerfile installs them; for local renders install them yourself.
Provisioning a real frame over Bluetooth also needs `pip install bleak`.

## Live tracking

From two hours before a listed flight leaves until half an hour after it
lands, the frames that show that list switch to the tracked-flight poster.
Looking inside it:

    flightframe tracking              # what is being followed, and why
    flightframe tracking --archive 5  # the last five finished flights
    flightframe api                   # API calls this month: cost, failures
    flightframe track <tenant> BA117  # follow a flight on one frame by hand
    flightframe track <tenant> off

(`flightframe` is `python -m flightframe.cli`, or
`docker compose exec renderer python -m flightframe.cli` in production.)
Every decision the tracker makes, and every answer FlightAware gives, is
kept per flight under `data/tracking/`; every API call is logged with its
cost under `data/api/`. A short flight costs roughly $0.25 to follow and a
long-haul roughly $0.60; `FLIGHTAWARE_MONTHLY_CAP_USD` in `.env` stops the
calls for the rest of the month once it is reached.

## Run (production)

    docker compose --profile cloud up -d --build

One small server, Caddy for TLS. [`DEPLOY.md`](DEPLOY.md) has the whole
procedure: the droplet, DNS, pointing a frame at the server, updates and
backups.

## Tests

    .venv/bin/python -m unittest discover tests

Everything runs offline. The suite covers the tracker against recorded
FlightAware answers, every poster state in both languages, multi-tenant
isolation over live HTTP, the dashboard pages, and a device-protocol
simulator.

## Data and credits

- Flight in progress: [FlightAware AeroAPI](https://www.flightaware.com/aeroapi/).
- Schedules: AeroDataBox or aviationstack (optional key).
- Routes: [adsbdb](https://adsbdb.com), keyless and volunteer-funded.
- Coastlines and country borders: [Natural Earth](https://www.naturalearthdata.com)
  1:50m, public domain.
- Aircraft outlines: fetched at runtime from
  [AircraftShapesSVG](https://github.com/RexKramer1/AircraftShapesSVG)
  (GPL-3.0) and cached, not redistributed here.

## Licence

Server code © Mattia Borsoi. `firmware/` is a separate work: a modified copy
of an Apache-2.0 project, copyright YODE PTE LTD, redistributed under that
licence with its `LICENSE`, `NOTICE` and copyright headers intact and the
changes described in `firmware/NOTICE`. The BLE provisioning tool vendors
Espressif's `esp_prov` modules under Apache-2.0 (see
`tools/provision/vendor/`). The sample posters and screenshots are renders
of made-up data over the repo's placeholder location. The fonts (all SIL
Open Font License) are installed by the Dockerfile and not redistributed
here.
