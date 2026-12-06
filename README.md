# flightframe

A cloud service that puts the flights you are actually taking on a
six-colour e-ink frame. Schedules come from a flight-data API, the flight
in progress from [FlightAware AeroAPI](https://www.flightaware.com/aeroapi/),
and routes from [adsbdb](https://adsbdb.com); the server renders 1200×1600
posters, and a
battery-powered ESP32 frame wakes every few minutes, downloads the latest
one, and goes back to sleep.

| | | |
|:---:|:---:|:---:|
| ![Flying next](docs/next.png) | ![Tracked flight](docs/flight.png) | ![Charge](docs/charge.png) |
| **Flying next** — a travel board, countdown and all, for a frame in someone else's house | **Tracked flight** — the one in the air right now, followed to the gate | **Low battery** — a dying frame explains itself |

Multi-tenant: each household gets an isolated dashboard (location, refresh
cadence, awake window, timezone, flight list) behind an invite-only login. The travel board speaks the tenant's language, fills
itself from a flight number (route, cities, times, aircraft, terminal,
delays), follows red-eyes across midnight, and hands the glass over to live
tracking while the flight is in the air.

## Layout

    flightframe/       server: renderers, web dashboard, device API
    firmware/          the ESP32 frame firmware (a fork, Apache-2.0 — see
                       firmware/NOTICE; separate licence from the rest)
    tools/provision/   one-time BLE provisioning of a frame (Wi-Fi + server)
    tools/simulate_frame.py   protocol conformance check, no hardware needed
    caddy/             TLS termination for cloud deployment
    tests/             offline test suite

## Run (development)

    python3 -m venv .venv && .venv/bin/pip install pillow cairosvg bleak
    cp .env.example .env
    .venv/bin/python -m flightframe.cli tenant add t1 --name You \
        --lat 51.5154 --lon -0.1410 --label "Oxford Circus"
    .venv/bin/python -m flightframe.cli user add t1 you@example.com
    .venv/bin/python -m flightframe.cli serve --host 127.0.0.1

Then in another terminal:

    .venv/bin/python -m flightframe.cli run-renderer --loop 180

## Live tracking

From two hours before a listed flight leaves until half an hour after it
lands, the frames that show that list switch to the tracked-flight poster.
One flight is one tracking session, shared by every frame; FlightAware is
the source of truth for whether it has left, where it is and when it
lands. Without a FlightAware key (or once the monthly spending cap in
`.env` is reached) the poster falls back to the airline schedule and says
that its progress is an estimate.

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
cost under `data/api/`.

## Run (production)

    docker compose --profile cloud up -d --build

See `caddy/Caddyfile` for the hostname, and `deploy.sh` for updates.

## Tests

    .venv/bin/python -m unittest discover tests

Everything runs offline; the suite includes multi-tenant isolation tests
over live HTTP and a device-protocol simulator.

## Licence

Server code © Mattia Borsoi. `firmware/` is a separate work: a modified copy
of an Apache-2.0 project, copyright YODE PTE LTD, redistributed under that
licence with its `LICENSE`, `NOTICE` and copyright headers intact and the
changes described in `firmware/NOTICE`. The BLE provisioning tool vendors Espressif's
`esp_prov` modules under Apache-2.0 (see `tools/provision/vendor/`).
The sample posters above are renders of synthetic data over the repo's
placeholder location; `tools/preview_posters.py` draws every state of both
posters the same way. The posters are set in Barlow Condensed, Inter and
IBM Plex Mono (all SIL Open Font License), which the Dockerfile installs
and which are not redistributed here.

The posters come in two styles. `classic` is the original drawing and what
every frame shows unless told otherwise; `swiss` is the December 2026
redesign (renders in `docs/redesign/`). The style is chosen per tenant, so
one frame can try the new posters while another keeps the old:

    flightframe tenant style <tenant> swiss      # or classic; omit to see it
