"""The dashboard and the frames' API, installable to an iOS home screen.

Stdlib only. One invite-only dashboard per household: a preview of what is
on the frame, the flight list, live tracking and the frame's settings, in
English or Italian. It serves whatever is currently in the tenant's output
directory — the renderer writes there on its own schedule and this just
reflects it, so neither needs to know about the other.

Installable as a PWA: Share → Add to Home Screen on iOS gives it an icon and a
full-screen launch with no browser chrome, which is close enough to a native
app for a thing that lives on your wall. A real Swift app would buy push
notifications and widgets, and cost weeks.

The page polls a small JSON endpoint and swaps an <img> only when that design's
mtime has actually changed, so it updates without the whole page flickering.
"""
from __future__ import annotations

import io
import json
import mimetypes
import re
import time
from datetime import datetime
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import auth, config, pages, palette
from .device import PREFIX as DEVICE_PREFIX
from .device import DeviceAPI
from .display import Selection
from .render import DESIGNS as _REGISTRY
from . import flightaware, tracking

# (name, title, blurb) triples for the page. Derived from the render registry
# so a new design cannot silently fail to appear here.
DESIGNS = [(d.name, d.title, d.blurb) for d in _REGISTRY]

MANIFEST = {
    "name": "flightframe",
    "short_name": "flightframe",
    "start_url": "/",
    "display": "standalone",
    "background_color": "#DAD8CE",
    "theme_color": "#2F4B7C",
    "icons": [
        {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
        {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"},
    ],
}

PAGE = """<!doctype html>
<html lang="__LANG__"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="FlightFrame">
<meta name="theme-color" content="#F4F2EC" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#131312" media="(prefers-color-scheme: dark)">
<link rel="manifest" href="/manifest.json">
<link rel="icon" type="image/png" href="/favicon.png">
<link rel="apple-touch-icon" href="/icon-192.png">
<title>FlightFrame</title>
<style>
  :root {
    color-scheme: light dark;
    --bg:#F4F2EC; --surface:#FAF9F5; --input:#FFFFFF; --fg:#181816;
    --muted:#5C5951; --line:#DDD9CE; --line-strong:#C8C3B6;
    --accent:#2F4B7C; --good:#3F6B4A; --warn:#9C7A14; --bad:#9E3B32;
    --ink:#181816; --paper:#DAD8CE; --bezel:#23211E; --mat:#ECE9E0;
    --mono:ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg:#131312; --surface:#1B1B19; --input:#141413; --fg:#ECEAE3;
      --muted:#9A968B; --line:#2F2E2A; --line-strong:#43413B;
      --accent:#7CA0D8; --good:#7AB38A; --warn:#D8B84E; --bad:#E07B72;
      --ink:#ECEAE3; --paper:#242320; --bezel:#090908; --mat:#2A2925;
    }
  }
  * { box-sizing:border-box; -webkit-tap-highlight-color:transparent; }
  body {
    margin:0; background:var(--bg); color:var(--fg);
    padding-bottom:max(48px, env(safe-area-inset-bottom));
    font:15px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    -webkit-font-smoothing:antialiased;
  }

  /* Six-ink Spectra 6 top hairline */
  .inks { display:flex; height:4px; }
  .inks i { flex:1; }
  .inks i:nth-child(1){background:#1B1B1B} .inks i:nth-child(2){background:#9E3B32}
  .inks i:nth-child(3){background:#C9A227} .inks i:nth-child(4){background:#3F6B4A}
  .inks i:nth-child(5){background:#2F4B7C} .inks i:nth-child(6){background:#DAD8CE}

  /* Sticky top bar: clean 3-zone contract */
  header.topbar {
    position:sticky; top:0; z-index:20;
    background:color-mix(in srgb, var(--surface) 94%, transparent);
    backdrop-filter:blur(8px);
    border-bottom:1px solid var(--line);
    padding-top:env(safe-area-inset-top);
  }
  .topbar-in {
    max-width:1220px; margin:0 auto; padding:0 20px; height:58px;
    display:flex; align-items:center; justify-content:space-between; gap:16px;
  }
  .brand { display:flex; align-items:center; gap:10px; min-width:0; }
  .brand img { width:26px; height:26px; border-radius:6px; border:1px solid var(--line); flex-shrink:0; }
  h1 { font-size:18px; font-weight:700; margin:0; letter-spacing:-0.015em; white-space:nowrap; }
  .status-line {
    font-size:13px; color:var(--muted); white-space:nowrap; overflow:hidden;
    text-overflow:ellipsis; font-variant-numeric:tabular-nums;
  }
  .status-line .stale { color:var(--warn); }
  .status-line .cold { color:var(--bad); font-weight:600; }
  #logout {
    flex-shrink:0; padding:8px 13px; min-height:36px; font-size:13px; font-weight:500;
    background:transparent; color:var(--muted); border:1px solid var(--line);
    border-radius:3px; cursor:pointer; white-space:nowrap;
    transition:color .15s, border-color .15s;
  }
  #logout:hover { color:var(--fg); border-color:var(--fg); }

  /* Two-column Swiss editorial layout */
  .wrap { max-width:1220px; margin:0 auto; padding:28px 20px 0; }
  .layout {
    display:grid; grid-template-columns:clamp(300px, 30vw, 390px) minmax(0, 1fr);
    gap:36px; align-items:start;
  }
  @media (max-width:920px) {
    .layout { grid-template-columns:1fr; gap:28px; }
    .status-line { display:none; }
  }

  /* Left column: sticky physical wall frame stage */
  .stage { position:sticky; top:78px; }
  @media (max-width:920px) { .stage { position:static; max-width:440px; margin:0 auto; width:100%; } }
  .stage-head {
    display:flex; align-items:baseline; justify-content:space-between; gap:12px;
    margin-bottom:12px;
  }
  .eyebrow {
    font-family:var(--mono); font-size:11.5px; font-weight:600;
    letter-spacing:0.06em; text-transform:uppercase; color:var(--muted);
  }
  .stage-state { font-size:13px; font-weight:600; color:var(--accent); }
  .bezel {
    background:var(--bezel); padding:12px;
    box-shadow:0 22px 44px -20px rgba(0,0,0,.38);
  }
  .mat { background:var(--mat); padding:12px; border:1px solid rgba(255,255,255,.08); }
  .glass {
    aspect-ratio:3/4; background:var(--paper); border:1px solid rgba(0,0,0,.14);
    overflow:hidden; display:block; text-decoration:none;
  }
  .glass img { width:100%; height:100%; object-fit:contain; display:block; }
  .glass.missing {
    display:grid; place-items:center; color:var(--muted); font-size:13px;
    text-align:center; padding:24px;
  }
  .stage-meta {
    margin-top:12px; display:flex; flex-wrap:wrap; align-items:center;
    justify-content:space-between; gap:8px; font-size:12.5px; color:var(--muted);
    font-family:var(--mono); font-variant-numeric:tabular-nums;
  }
  .stage-meta a { color:var(--accent); text-decoration:none; font-family:inherit; }
  .stage-meta a:hover { text-decoration:underline; }

  /* Compact segmented view switcher (only shown when >1 poster exists) */
  .seg {
    margin-top:14px; display:flex; gap:4px; padding:3px;
    background:var(--surface); border:1px solid var(--line); border-radius:3px;
  }
  .seg[hidden] { display:none; }
  .seg button {
    flex:1; padding:8px 10px; min-height:36px; font-size:12.5px; font-weight:600;
    border:none; border-radius:2px; background:transparent; color:var(--muted);
    cursor:pointer; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;
    transition:background-color .15s, color .15s;
  }
  .seg button.on { background:var(--ink); color:var(--surface); }
  .seg button:not(.on):hover { color:var(--fg); }

  /* Right column: operational sections separated by clean borders */
  .workspace { display:flex; flex-direction:column; gap:24px; min-width:0; }
  .panel {
    background:var(--surface); border:1px solid var(--line); border-radius:4px;
    padding:22px 24px;
  }
  @media (max-width:600px) { .panel { padding:18px 16px; } }
  .panel-head {
    display:flex; flex-wrap:wrap; align-items:baseline; justify-content:space-between;
    gap:8px 16px; margin-bottom:14px;
  }
  .panel h2 { font-size:16px; font-weight:700; margin:0; letter-spacing:-0.01em; }
  .panel .sub { font-size:13px; color:var(--muted); }
  .panel .sub.ok { color:var(--good); font-weight:500; }
  .panel .sub.err { color:var(--bad); font-weight:500; }

  /* Controls */
  .row { display:flex; gap:10px; flex-wrap:wrap; align-items:stretch; }
  input, select {
    font-family:inherit; font-size:16px; line-height:1.35;
    padding:10px 12px; min-height:42px;
    border:1px solid var(--line); border-radius:3px;
    background:var(--input); color:var(--fg); min-width:0;
    transition:border-color .15s;
  }
  input:focus, select:focus {
    outline:2px solid var(--accent); outline-offset:-1px; border-color:var(--accent);
  }
  #flight { flex:1 1 160px; font-family:var(--mono); font-weight:600; text-transform:uppercase; letter-spacing:0.04em; }
  button {
    font-family:inherit; font-size:14px; line-height:1; font-weight:600;
    padding:10px 16px; min-height:42px;
    border-radius:3px; border:1px solid var(--line-strong); background:var(--surface);
    color:var(--fg); cursor:pointer; white-space:nowrap;
    transition:background-color .15s, color .15s, border-color .15s, transform .1s;
  }
  button:hover { border-color:var(--fg); }
  button:focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
  button:active { transform:scale(.99); }
  button.primary { background:var(--ink); border-color:var(--ink); color:var(--surface); }
  button.primary:hover { background:var(--accent); border-color:var(--accent); color:#fff; }
  button.danger { color:var(--bad); border-color:color-mix(in srgb, var(--bad) 45%, var(--line)); }
  button.danger:hover { background:var(--bad); border-color:var(--bad); color:#fff; }
  button[hidden] { display:none; }
  .note { font-size:13px; color:var(--muted); margin-top:10px; line-height:1.5; }
  .note.err { color:var(--bad); font-weight:500; }
  .note.ok { color:var(--good); font-weight:500; }

  /* Active tracked flight readout */
  .tracked-box {
    padding:14px 16px; margin-bottom:14px; border:1px solid var(--line);
    border-radius:3px; background:var(--bg);
  }
  .tracked-top {
    display:flex; flex-wrap:wrap; align-items:baseline; justify-content:space-between;
    gap:6px 14px;
  }
  .tracked-id { display:flex; align-items:baseline; gap:10px; flex-wrap:wrap; }
  .tracked-id b { font-family:var(--mono); font-size:18px; font-weight:700; letter-spacing:0.02em; }
  .tracked-route { font-size:15px; font-weight:600; }
  .tracked-phase { font-size:13px; font-weight:600; color:var(--accent); }
  .tracked-phase.air { color:var(--good); }
  .tracked-phase.gap { color:var(--warn); }
  .tracked-phase.down { color:var(--accent); }
  .tracked-meta {
    margin-top:6px; font-size:13px; color:var(--muted);
    font-family:var(--mono); font-variant-numeric:tabular-nums;
  }
  .prog { margin-top:10px; height:4px; background:var(--line); overflow:hidden; }
  .prog i { display:block; height:100%; background:var(--good); transition:width .3s; }
  .prog i.gap { background:var(--warn); }
  .prog i.down { background:var(--accent); }

  /* Optional design picker (hidden automatically when only 1 design exists) */
  #picker-panel[hidden] { display:none; }
  #picker { display:flex; gap:8px; flex-wrap:wrap; }
  #picker button.on { background:var(--ink); border-color:var(--ink); color:var(--surface); }
  #picker button.next { border-color:var(--accent); color:var(--accent); }

  footer.colophon {
    max-width:1220px; margin:32px auto 0; padding:18px 20px 0;
    border-top:1px solid var(--line); color:var(--muted); font-size:12.5px;
    display:flex; flex-wrap:wrap; justify-content:space-between; gap:8px 16px;
  }
</style>
</head><body>
<div class="inks" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i></div>

<header class="topbar">
  <div class="topbar-in">
    <div class="brand">
      <img src="/favicon.png" alt="">
      <h1>FlightFrame</h1>
    </div>
    <div class="status-line" id="status" data-i18n="loading">Loading&hellip;</div>
    <button id="logout" type="button" data-i18n="sign_out" data-i18n-title="sign_out_title" title="Sign out of this browser">Sign out</button>
  </div>
</header>

<main class="wrap">
  <div class="layout">
    <aside class="stage" aria-label="Live frame preview" data-i18n-aria="stage_aria">
      <div class="stage-head">
        <span class="eyebrow" data-i18n="on_the_wall">On the wall</span>
        <span class="stage-state" id="stage_state" data-i18n="loading">Loading&hellip;</span>
      </div>
      <div class="bezel">
        <div class="mat">
          <a class="glass missing" id="stage_link" target="_blank" rel="noopener">
            <span id="stage_img_wrap" data-i18n="waiting_render">Waiting for first render&hellip;</span>
          </a>
        </div>
      </div>
      <div class="seg" id="stage_tabs" hidden role="tablist" aria-label="Rendered posters" data-i18n-aria="tabs_aria"></div>
      <div class="stage-meta">
        <span id="stage_stamp">&mdash;</span>
        <a id="stage_open" target="_blank" rel="noopener" hidden data-i18n="open_png">Open full PNG &rarr;</a>
      </div>
    </aside>

    <div class="workspace">
      <section class="panel" id="picker-panel" hidden>
        <div class="panel-head">
          <h2 data-i18n="poster_mode">Poster mode</h2>
          <span class="sub" id="picknote"></span>
        </div>
        <div id="picker"></div>
      </section>

      <section class="panel" id="track-panel">
        <div class="panel-head">
          <h2 data-i18n="track_heading">Track a flight</h2>
          <span class="sub" data-i18n="track_sub">Takes over the frame until 30 min after landing</span>
        </div>
        <div id="tracked"></div>
        <div class="row">
          <input id="flight" placeholder="BA117" autocapitalize="characters"
                 autocomplete="off" autocorrect="off" spellcheck="false"
                 enterkeyhint="go" aria-label="Flight number" data-i18n-aria="flight_no">
          <button class="primary" id="go" type="button" data-i18n="track_btn">Track flight</button>
          <button class="danger" id="stop" type="button" hidden data-i18n="stop_btn">Stop tracking</button>
        </div>
        <div class="note" id="note" data-i18n="track_hint">Enter a flight number to follow it live right away, or add upcoming flights below so tracking starts automatically.</div>
      </section>

      <!--SETTINGS-->
    </div>
  </div>
</main>

<footer class="colophon">
  <span data-i18n="colophon_hw">FlightFrame &middot; 13.3&Prime; six-colour e-paper</span>
  <span id="footer_status" data-i18n="colophon_auto">Updates automatically</span>
</footer>

<script>
const DESIGNS = __DESIGNS__;
const I18N = {
  en: {
    loading: 'Loading…',
    sign_out: 'Sign out',
    sign_out_title: 'Sign out of this browser',
    stage_aria: 'Live frame preview',
    tabs_aria: 'Rendered posters',
    on_the_wall: 'On the wall',
    waiting_render: 'Waiting for first render…',
    no_poster: 'No poster yet',
    open_png: 'Open full PNG →',
    poster_mode: 'Poster mode',
    track_heading: 'Track a flight',
    track_sub: 'Takes over the frame until 30 min after landing',
    track_btn: 'Track flight',
    stop_btn: 'Stop tracking',
    track_hint: 'Enter a flight number to follow it live right away, or add upcoming flights below so tracking starts automatically.',
    colophon_hw: 'FlightFrame · 13.3″ six-colour e-paper',
    colophon_auto: 'Updates automatically',
    working: 'Working…',
    offline: 'Could not reach the server.',
    unreachable: 'Server unreachable',
    no_renders: 'no renders yet',
    updated_ago: 'updated {age}',
    showing_now: 'Showing now · {title}',
    not_on_frame: 'Not on the frame · {title}',
    standby: 'Standby · {title}',
    live_suffix: ' (live)',
    design_next: 'Flying next',
    design_flight: 'Tracked flight',
    design_last_flight: 'Last tracked flight',
    poster_alt: '{title} poster preview',
    picker_tracking: '{label} is on the frame; returns to {design} after landing.',
    picker_idle: 'Shown until you pick another design.',
    phase_scheduled: 'Not yet airborne',
    phase_airborne: 'In the air',
    phase_airborne_est: 'In the air (estimated)',
    phase_landed: 'Landed',
    flown_pct: '{pct}% flown',
    min_left: '{m} min left',
    hm_left: '{h}h {m}m left',
    wakes_every: 'wakes every {m} min',
    age_s: '{n}s ago',
    age_m: '{n} min ago',
    age_h: '{n} h ago',
    age_d: '{n} d ago',
    flights_heading: 'Flights',
    flights_sub: 'Automatically tracked on departure day',
    flights_follow: 'This frame shares its flight list with the traveller’s account.',
    flights_empty: 'No upcoming flights scheduled. Add a flight number and date below — the route fills in automatically.',
    col_date: 'Date',
    col_flight: 'Flight',
    col_route: 'Route',
    col_aircraft: 'Aircraft',
    col_status: 'Status',
    st_tracking: 'In flight',
    st_upcoming: 'Scheduled',
    st_done: 'Completed',
    st_missed: 'Not tracked',
    remove: 'Remove',
    confirm_remove: 'Confirm?',
    past_flights: 'Past flights ({n})',
    flight_no: 'Flight number',
    dep_date: 'Departure date',
    add_flight: 'Add flight',
    opt_details: 'Optional details (time, airports, aircraft, note)',
    dep_time: 'Departure time',
    from_iata: 'From (IATA)',
    to_iata: 'To (IATA)',
    aircraft: 'Aircraft',
    note_label: 'Note',
    note_placeholder: 'e.g. Visiting home',
    fl_hint: 'Route airports autofill from the flight number when left blank.',
    fl_added: 'Flight added.',
    fl_add_err: 'Could not add flight.',
    settings_heading: 'Frame settings',
    settings_sub: 'Applied on the next render and wake',
    s_label: 'Place label',
    s_label_tip: 'Printed in the poster footer. Use a room or city name, not a street address.',
    s_units: 'Units',
    s_units_tip: 'Distance, speed, and altitude formatting on the posters.',
    u_metric: 'Metric (km / m)',
    u_aviation: 'Aviation (nm / ft)',
    s_refresh: 'Refresh interval (minutes)',
    s_refresh_tip: 'How often the frame wakes for a fresh poster (3–360). Longer stretches battery.',
    s_awake: 'Awake hours',
    s_awake_tip: 'Outside this window the frame sleeps on its last poster.',
    s_from_aria: 'Awake from',
    s_until_aria: 'Awake until',
    s_tz: 'Timezone',
    s_tz_tip: 'IANA timezone used for awake hours and local timestamps.',
    s_coords_sum: 'Frame location coordinates',
    s_coords_lbl: 'Coordinates (latitude / longitude)',
    s_coords_tip: 'Where the frame hangs. Fill with browser location or paste decimal coordinates.',
    s_lat_ph: 'Latitude',
    s_lon_ph: 'Longitude',
    s_locate: 'Use my location',
    s_save: 'Save settings',
    s_saved: 'Saved — takes effect on the next render and wake.',
    s_save_err: 'Could not save settings.',
    s_check_field: 'Check the highlighted field.',
    s_awake_err: 'Awake window must start before it ends.',
    s_loc_unavail: 'Location is not available in this browser.',
    s_loc_refused: 'Location refused: {msg}'
  },
  it: {
    loading: 'Caricamento…',
    sign_out: 'Esci',
    sign_out_title: 'Disconnetti questo browser',
    stage_aria: 'Anteprima della cornice',
    tabs_aria: 'Poster generati',
    on_the_wall: 'Sulla parete',
    waiting_render: 'In attesa del primo aggiornamento…',
    no_poster: 'Nessun poster',
    open_png: 'Apri PNG completo →',
    poster_mode: 'Modalità poster',
    track_heading: 'Segui un volo',
    track_sub: 'Rimane sulla cornice fino a 30 min dopo l’atterraggio',
    track_btn: 'Segui volo',
    stop_btn: 'Interrompi',
    track_hint: 'Inserisci un numero di volo per seguirlo subito, oppure aggiungi i prossimi voli qui sotto per avviarlo in automatico.',
    colophon_hw: 'FlightFrame · e-paper a 6 colori da 13,3″',
    colophon_auto: 'Aggiornamento automatico',
    working: 'Operazione in corso…',
    offline: 'Impossibile raggiungere il server.',
    unreachable: 'Server non raggiungibile',
    no_renders: 'nessun aggiornamento',
    updated_ago: 'aggiornato {age}',
    showing_now: 'Visibile ora · {title}',
    not_on_frame: 'Non sulla cornice · {title}',
    standby: 'In attesa · {title}',
    live_suffix: ' (ora)',
    design_next: 'Prossimi voli',
    design_flight: 'Volo seguito',
    design_last_flight: 'Ultimo volo seguito',
    poster_alt: 'Anteprima poster {title}',
    picker_tracking: '{label} è sulla cornice; torna a {design} dopo l’atterraggio.',
    picker_idle: 'Visibile finché non scegli un altro poster.',
    phase_scheduled: 'Non ancora partito',
    phase_airborne: 'In volo',
    phase_airborne_est: 'In volo (stimato)',
    phase_landed: 'Atterrato',
    flown_pct: '{pct}% percorso',
    min_left: '{m} min all’arrivo',
    hm_left: '{h}h {m}m all’arrivo',
    wakes_every: 'si aggiorna ogni {m} min',
    age_s: '{n}s fa',
    age_m: '{n} min fa',
    age_h: '{n} h fa',
    age_d: '{n} g fa',
    flights_heading: 'Voli',
    flights_sub: 'Seguiti automaticamente il giorno della partenza',
    flights_follow: 'Questa cornice condivide la lista voli con l’account del viaggiatore.',
    flights_empty: 'Nessun volo in programma. Aggiungi numero di volo e data qui sotto — la rotta si compila da sola.',
    col_date: 'Data',
    col_flight: 'Volo',
    col_route: 'Rotta',
    col_aircraft: 'Aereo',
    col_status: 'Stato',
    st_tracking: 'In volo',
    st_upcoming: 'In programma',
    st_done: 'Completato',
    st_missed: 'Non tracciato',
    remove: 'Rimuovi',
    confirm_remove: 'Conferma?',
    past_flights: 'Voli passati ({n})',
    flight_no: 'Numero di volo',
    dep_date: 'Data di partenza',
    add_flight: 'Aggiungi volo',
    opt_details: 'Dettagli facoltativi (orario, aeroporti, aereo, nota)',
    dep_time: 'Orario partenza',
    from_iata: 'Da (IATA)',
    to_iata: 'A (IATA)',
    aircraft: 'Aereo',
    note_label: 'Nota',
    note_placeholder: 'es. Ritorno a casa',
    fl_hint: 'Gli aeroporti della rotta si compilano dal numero di volo se lasciati vuoti.',
    fl_added: 'Volo aggiunto.',
    fl_add_err: 'Impossibile aggiungere il volo.',
    settings_heading: 'Impostazioni cornice',
    settings_sub: 'Applicate al prossimo aggiornamento e risveglio',
    s_label: 'Nome luogo',
    s_label_tip: 'Stampato in fondo al poster. Usa il nome di una stanza o città, non un indirizzo.',
    s_units: 'Unità di misura',
    s_units_tip: 'Formato di distanza, velocità e quota sui poster.',
    u_metric: 'Metriche (km / m)',
    u_aviation: 'Aeronautiche (nm / ft)',
    s_refresh: 'Intervallo aggiornamento (minuti)',
    s_refresh_tip: 'Ogni quanto si risveglia la cornice (3–360). Valori più alti allungano la batteria.',
    s_awake: 'Orario attivo',
    s_awake_tip: 'Fuori da questa fascia la cornice resta ferma sull’ultimo poster.',
    s_from_aria: 'Attiva dalle',
    s_until_aria: 'Attiva fino alle',
    s_tz: 'Fuso orario',
    s_tz_tip: 'Fuso orario IANA usato per l’orario attivo e gli orari locali.',
    s_coords_sum: 'Coordinate della cornice',
    s_coords_lbl: 'Coordinate (latitudine / longitudine)',
    s_coords_tip: 'Dove si trova la cornice. Usa la posizione del browser o incolla coordinate decimali.',
    s_lat_ph: 'Latitudine',
    s_lon_ph: 'Longitudine',
    s_locate: 'Usa la mia posizione',
    s_save: 'Salva impostazioni',
    s_saved: 'Salvato — attivo dal prossimo aggiornamento e risveglio.',
    s_save_err: 'Impossibile salvare le impostazioni.',
    s_check_field: 'Controlla il campo evidenziato.',
    s_awake_err: 'L’orario di inizio deve precedere quello di fine.',
    s_loc_unavail: 'Posizione non disponibile in questo browser.',
    s_loc_refused: 'Posizione negata: {msg}'
  }
};
const MONTHS = {
  en: ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'],
  it: ['gen','feb','mar','apr','mag','giu','lug','ago','set','ott','nov','dic']
};
let curLang = ('__LANG__' === 'it') ? 'it' : 'en';

function T(k, vars) {
  let s = (I18N[curLang] && I18N[curLang][k]) || I18N.en[k] || k;
  if (vars) {
    for (const key in vars) s = s.split('{' + key + '}').join(String(vars[key]));
  }
  return s;
}

function applyLang(lang) {
  curLang = lang === 'it' ? 'it' : 'en';
  document.documentElement.lang = curLang;
  document.querySelectorAll('[data-i18n]').forEach(el => {
    el.textContent = T(el.dataset.i18n);
  });
  document.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
    el.placeholder = T(el.dataset.i18nPlaceholder);
  });
  document.querySelectorAll('[data-i18n-title]').forEach(el => {
    el.title = T(el.dataset.i18nTitle);
  });
  document.querySelectorAll('[data-i18n-aria]').forEach(el => {
    el.setAttribute('aria-label', T(el.dataset.i18nAria));
  });
}

function fmtDate(iso) {
  const p = String(iso || '').split('-');
  if (p.length !== 3) return iso || '';
  const m = parseInt(p[1], 10) - 1;
  const d = parseInt(p[2], 10);
  const ms = MONTHS[curLang] || MONTHS.en;
  if (!d || !ms[m]) return iso;
  return d + ' ' + ms[m] + ' ' + p[0];
}

const statusEl = document.getElementById('status');
const footerStatusEl = document.getElementById('footer_status');
const noteEl = document.getElementById('note');
const trackedEl = document.getElementById('tracked');
const stopBtn = document.getElementById('stop');
const stageLink = document.getElementById('stage_link');
const stageOpen = document.getElementById('stage_open');
const stageWrap = document.getElementById('stage_img_wrap');
const stageStamp = document.getElementById('stage_stamp');
const stageState = document.getElementById('stage_state');
const stageTabs = document.getElementById('stage_tabs');

const seen = {};
let activePreview = null;
let lastState = null;

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({
    '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
  }[c]));
}

function ago(s) {
  if (s < 60) return T('age_s', {n: Math.round(s)});
  if (s < 3600) return T('age_m', {n: Math.round(s / 60)});
  if (s < 86400) return T('age_h', {n: Math.round(s / 3600)});
  return T('age_d', {n: Math.round(s / 86400)});
}

function designTitle(name) {
  if (name === 'next') return T('design_next');
  if (name === 'flight') return T('design_flight');
  const m = DESIGNS.find(x => x[0] === name);
  return m ? m[1] : name;
}

function resetTargetNote(target, idleText) {
  clearTimeout(target._timer);
  target.classList.remove('ok', 'err');
  if (idleText != null) target.textContent = idleText;
}

document.getElementById('logout').onclick = async () => {
  try {
    await fetch('/logout', {method:'POST',
      headers:{'Content-Type':'application/json'}, body:'{}'});
  } finally { location.href = '/login'; }
};

async function sendTo(path, body, target, idleTextFn) {
  clearTimeout(target._timer);
  target.classList.remove('ok', 'err');
  target.textContent = T('working');
  let ok = false;
  try {
    const r = await fetch(path, {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify(body || {})
    });
    const d = await r.json();
    ok = !!d.ok;
    target.textContent = d.message || '';
    target.classList.add(ok ? 'ok' : 'err');
    poll();
  } catch (e) {
    target.classList.add('err');
    target.textContent = T('offline');
  }
  if (idleTextFn) {
    target._timer = setTimeout(() => resetTargetNote(target, idleTextFn()), ok ? 4500 : 8000);
  }
}

document.getElementById('go').onclick = () =>
  sendTo('/api/track', {flight: document.getElementById('flight').value}, noteEl, () => T('track_hint'));
stopBtn.onclick = () => sendTo('/api/untrack', {}, noteEl, () => T('track_hint'));
document.getElementById('flight').addEventListener('keydown', e => {
  if (e.key === 'Enter') document.getElementById('go').click();
});
document.getElementById('flight').addEventListener('input', () => {
  if (noteEl.classList.contains('ok') || noteEl.classList.contains('err')) {
    resetTargetNote(noteEl, T('track_hint'));
  }
});

function pickerIdleText(state) {
  if (!state) return T('picker_idle');
  return state.tracking
    ? T('picker_tracking', {label: state.tracking.label, design: designTitle(state.selected)})
    : T('picker_idle');
}

function drawPicker(state) {
  const panel = document.getElementById('picker-panel');
  const p = document.getElementById('picker');
  const multi = (state.selectable || []).length > 1;
  panel.hidden = !multi;
  if (!multi) return;
  if (p.dataset.built !== curLang) {
    p.innerHTML = '<button data-design="flight" disabled>' + esc(designTitle('flight')) + '</button>' +
      state.selectable.map(n =>
        '<button type="button" data-design="' + esc(n) + '">' + esc(designTitle(n)) + '</button>'
      ).join('');
    p.dataset.built = curLang;
    p.querySelectorAll('button:not([disabled])').forEach(b =>
      b.onclick = () => sendTo('/api/design', {design: b.dataset.design},
                               document.getElementById('picknote'),
                               () => pickerIdleText(lastState)));
  }
  const flightBtn = p.querySelector('[data-design="flight"]');
  flightBtn.hidden = !state.tracking;
  p.querySelectorAll('button').forEach(b => {
    const isShowing = b.dataset.design === state.showing;
    const isNext = !!state.tracking && b.dataset.design === state.selected;
    b.className = isShowing ? 'on' : (isNext ? 'next' : '');
  });
  const picknote = document.getElementById('picknote');
  if (!picknote.classList.contains('ok') && !picknote.classList.contains('err')) {
    picknote.textContent = pickerIdleText(state);
  }
}

function phaseText(t) {
  if (t.status === 'scheduled') return T('phase_scheduled');
  if (t.status === 'airborne') return t.estimated ? T('phase_airborne_est') : T('phase_airborne');
  if (t.status === 'landed') return T('phase_landed');
  return t.status_text || t.status || '';
}

function renderTracked(t) {
  stopBtn.hidden = !t;
  if (!t) { trackedEl.innerHTML = ''; return; }
  const cls = t.status === 'airborne' ? (t.estimated ? 'gap' : 'air')
            : t.status === 'landed' ? 'down' : '';
  const bits = [];
  if (t.progress != null) bits.push(T('flown_pct', {pct: Math.round(t.progress * 100)}));
  if (t.eta_minutes != null && t.status !== 'landed') {
    const m = Math.round(t.eta_minutes);   // round first: 179.6 is 3h 00m, not 2h 60m
    bits.push(m < 60 ? T('min_left', {m})
      : T('hm_left', {h: Math.floor(m / 60), m: String(m % 60).padStart(2, '0')}));
  }
  if (t.panel_interval_s) bits.push(T('wakes_every', {m: Math.round(t.panel_interval_s / 60)}));
  const route = String(t.route || '').replace(' to ', ' → ');
  const pct = t.status === 'landed' ? 100 : Math.max(2, Math.min(100, Math.round((t.progress || 0) * 100)));
  trackedEl.innerHTML =
    '<div class="tracked-box">' +
      '<div class="tracked-top">' +
        '<div class="tracked-id"><b>' + esc(t.label) + '</b><span class="tracked-route">' + esc(route) + '</span></div>' +
        '<span class="tracked-phase ' + cls + '">' + esc(phaseText(t)) + '</span>' +
      '</div>' +
      (bits.length ? '<div class="tracked-meta">' + esc(bits.join(' · ')) + '</div>' : '') +
      (t.status !== 'scheduled' ? '<div class="prog"><i class="' + cls + '" style="width:' + pct + '%"></i></div>' : '') +
    '</div>';
}

function drawStage(state) {
  const existing = (state.designs || []).filter(d => d.exists);
  if (!existing.length) {
    stageState.textContent = T('no_poster');
    stageLink.className = 'glass missing';
    stageWrap.textContent = T('waiting_render');
    stageStamp.textContent = '—';
    stageTabs.hidden = true;
    stageLink.removeAttribute('href');
    stageOpen.hidden = true;
    seen._stageKey = seen._tabsKey = null;
    return;
  }
  // The stage follows the frame: when what is on the wall changes (a flight
  // starts or ends), go back to it, whichever tab the reader had picked.
  if (seen._showing !== state.showing || !activePreview ||
      !existing.some(d => d.name === activePreview)) {
    seen._showing = state.showing;
    activePreview = existing.some(d => d.name === state.showing) ? state.showing : existing[0].name;
  }
  const cur = existing.find(d => d.name === activePreview) || existing[0];
  // The tracked-flight poster stays on disk after its flight is over: with
  // nothing tracked it is the last flight, not something waiting its turn.
  const titleOf = d => d.on_demand && !state.tracking ? T('design_last_flight') : designTitle(d.name);
  const title = titleOf(cur);
  stageState.textContent = cur.name === state.showing ? T('showing_now', {title})
    : (cur.on_demand && !state.tracking ? T('not_on_frame', {title}) : T('standby', {title}));
  const href = '/img/' + encodeURIComponent(cur.name) + '.png?v=' + cur.mtime;
  stageLink.href = href;
  stageOpen.href = href;
  stageOpen.hidden = false;
  if (seen._stageKey !== cur.name + ':' + cur.mtime + ':' + curLang) {
    seen._stageKey = cur.name + ':' + cur.mtime + ':' + curLang;
    stageLink.className = 'glass';
    stageWrap.innerHTML = '<img alt="' + esc(T('poster_alt', {title})) + '" src="' + href + '">';
  }
  stageStamp.textContent = cur.clock + ' · ' + ago(cur.age) + ' · ' + cur.kb + ' kB';

  stageTabs.hidden = existing.length < 2;
  // Rebuilt only when something changed: redrawing every poll would take
  // keyboard focus off the tab the reader is on.
  const tabsKey = existing.map(d => d.name).join(',') + '|' + cur.name + '|' +
                  state.showing + '|' + !!state.tracking + '|' + curLang;
  if (existing.length >= 2 && seen._tabsKey !== tabsKey) {
    seen._tabsKey = tabsKey;
    stageTabs.innerHTML = existing.map(d => {
      const label = titleOf(d) + (d.name === state.showing ? T('live_suffix') : '');
      const on = d.name === cur.name;
      return '<button type="button" role="tab" aria-selected="' + on + '" class="' + (on ? 'on' : '') + '" data-p="' + esc(d.name) + '">' + esc(label) + '</button>';
    }).join('');
    stageTabs.querySelectorAll('button').forEach(b => {
      b.onclick = () => { activePreview = b.dataset.p; if (lastState) drawStage(lastState); };
    });
  }
}

// The renderer rewrites a poster only when its pixels change, so an old
// file is a fault only where the picture is bound to change: a flight in
// the air (its clock moves), and a board with a flight on it (its countdown
// turns over every midnight). A flight waiting at the gate, one that has
// landed, and an empty board can sit unchanged for hours and be healthy.
function freshnessClass(age, state) {
  if (age === Infinity) return '';
  const t = state.tracking;
  if (t) {
    if (t.status !== 'airborne') return '';
    const base = Math.max(t.panel_interval_s || 900, 900);
    return age < base * 2 ? '' : (age < base * 4 ? 'stale' : 'cold');
  }
  const counting = typeof lastFlightsPayload !== 'undefined' && lastFlightsPayload &&
    (lastFlightsPayload.flights || []).some(f => f.status === 'upcoming' || f.status === 'tracking');
  if (!counting) return '';
  return age < 26 * 3600 ? '' : (age < 48 * 3600 ? 'stale' : 'cold');
}

async function poll() {
  let state;
  try { state = await (await fetch('/api/state', {cache:'no-store'})).json(); }
  catch (e) {
    statusEl.innerHTML = '<span class="cold">' + esc(T('unreachable')) + '</span>';
    return;
  }
  lastState = state;
  renderTracked(state.tracking);
  drawPicker(state);
  drawStage(state);

  const activeDesign = (state.designs || []).find(d => d.name === state.showing && d.exists);
  let newest = activeDesign ? activeDesign.age : Infinity;
  if (newest === Infinity) {
    for (const d of (state.designs || [])) {
      if (d.exists) newest = Math.min(newest, d.age);
    }
  }
  const cls = freshnessClass(newest, state);
  const stamp = newest === Infinity ? T('no_renders') : T('updated_ago', {age: ago(newest)});
  statusEl.innerHTML = esc(state.label) + ' · <span class="' + cls + '">' + esc(stamp) + '</span>';
  footerStatusEl.textContent = state.label + ' · ' + stamp;
}

applyLang(curLang);
poll();
setInterval(poll, 5000);
</script></body></html>"""

# What the server answers to a dashboard action, for a tenant whose language
# is Italian. The English is the source: the functions that produce it are
# left alone, and a sentence that is not listed here goes out as it is.
_IT = {
    "Nothing was being tracked.": "Nessun volo era seguito.",
    "Tracking stopped.": "Il volo non è più seguito.",
    "Enter a flight number, for example BA117.":
        "Inserisci un numero di volo, per esempio BA117.",
    "Live tracking needs a FlightAware API key.":
        "Per seguire un volo dal vivo serve una chiave API FlightAware.",
    "FlightAware could not be reached (or this month's budget is spent). "
    "Try again shortly.":
        "FlightAware non è raggiungibile (o il budget di questo mese è "
        "esaurito). Riprova tra poco.",
    "flight number as printed on the ticket, e.g. BA117":
        "Numero di volo come stampato sul biglietto, es. BA117",
    "date must be YYYY-MM-DD": "La data deve essere nel formato AAAA-MM-GG",
    "that date is in the past": "Questa data è già passata",
    "departure time must be HH:MM": "L’orario di partenza deve essere HH:MM",
    "lat is not a number": "La latitudine non è un numero",
    "lon is not a number": "La longitudine non è un numero",
    "latitude must be between -90 and 90":
        "La latitudine deve essere tra -90 e 90",
    "longitude must be between -180 and 180":
        "La longitudine deve essere tra -180 e 180",
    "refresh must be 3–360 minutes":
        "L’intervallo deve essere tra 3 e 360 minuti",
    "label must be 1–40 characters":
        "Il nome del luogo deve avere da 1 a 40 caratteri",
    "awake from must be HH:MM": "L’orario di inizio deve essere HH:MM",
    "awake until must be HH:MM": "L’orario di fine deve essere HH:MM",
    "set both awake times together": "Imposta insieme i due orari",
    "awake window must start before it ends":
        "L’orario di inizio deve precedere quello di fine",
    "units must be metric or aviation":
        "Le unità devono essere metriche o aeronautiche",
    "malformed settings payload": "Impostazioni non valide",
}
_IT_PATTERNS = (
    (re.compile(r"Tracking (.+): (\S+) to (\S+)\."),
     r"Ora segui \1: \2 → \3."),
    (re.compile(r"(.+) is on the traveller's flight list; it leaves the "
                r"frame by itself half an hour after landing\."),
     r"\1 è nella lista voli del viaggiatore; lascia la cornice da solo "
     r"mezz’ora dopo l’atterraggio."),
    (re.compile(r"unknown timezone (.+) — use an IANA name like "
                r"Europe/London"),
     r"Fuso orario \1 sconosciuto — usa un nome IANA come Europe/Rome"),
)


def in_language(message: str, lang: str | None) -> str:
    """A reply to a dashboard action, in the tenant's language."""
    if lang != "it" or not message:
        return message
    if message in _IT:
        return _IT[message]
    for pattern, template in _IT_PATTERNS:
        if pattern.fullmatch(message):
            return pattern.sub(template, message)
    return message


STATUS_TEXT = {
    tracking.SCHEDULED: "not yet airborne",
    tracking.AIRBORNE: "in the air",
    tracking.LANDED: "landed",
}


def _icon(size: int) -> bytes:
    """The mark: a top-view airliner climbing across the poster paper.

    Same visual language as the glass — an ink silhouette on paper, nothing
    else. Drawn at 4x and downsampled so it stays crisp at favicon sizes.
    """
    import math

    from PIL import Image, ImageDraw
    s = size * 4
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    paper = palette.RGB["white"]
    navy = (0x2F, 0x4B, 0x7C)
    red = palette.RGB["red"]
    ink = palette.RGB["black"]

    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=s * 0.22, fill=paper,
                        outline=ink, width=max(4, s // 44))

    # Airliner top view, nose-up in unit coords (x, y), y down; right half —
    # mirrored for the left. Proportions eyeballed from the shape library.
    half = [
        (0.000, -0.460),           # nose tip
        (0.052, -0.380),
        (0.060, -0.130),           # fuselage at wing root
        (0.420,  0.100),           # wing leading edge to tip
        (0.420,  0.170),           # wing tip chord
        (0.066,  0.080),           # trailing edge back to fuselage
        (0.058,  0.300),           # rear fuselage
        (0.190,  0.410),           # tailplane tip
        (0.190,  0.462),
        (0.040,  0.410),           # tail root
        (0.000,  0.470),           # tail end
    ]
    outline = half + [(-x, y) for x, y in reversed(half)]

    angle = math.radians(38)       # climbing to the north-east
    ca, sa = math.cos(angle), math.sin(angle)
    cx, cy, scale = s * 0.55, s * 0.46, s * 0.70
    pts = [(cx + (x * ca - y * sa) * scale, cy + (x * sa + y * ca) * scale)
           for x, y in outline]
    d.polygon(pts, fill=navy)

    # Two fading contrail dashes trailing behind the tail.
    nose = (math.sin(math.radians(38)), -math.cos(math.radians(38)))
    for gap, ln, w in [(0.56, 0.13, 0.050), (0.78, 0.08, 0.038)]:
        x0 = cx - nose[0] * scale * gap
        y0 = cy - nose[1] * scale * gap
        x1 = cx - nose[0] * scale * (gap + ln)
        y1 = cy - nose[1] * scale * (gap + ln)
        d.line([x0, y0, x1, y1], fill=red, width=int(s * w))

    img = img.resize((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


MAX_BODY = 64 * 1024      # public internet: nothing here needs a bigger POST

SESSION_COOKIE = "ff_session"



def _range_start(header: str | None, total: int) -> int | None:
    """"bytes=123-" -> 123; None for no/unsupported Range header."""
    if not header or not header.startswith("bytes="):
        return None
    spec = header[6:].strip()
    if not spec.endswith("-") or spec.count("-") != 1:
        return None
    try:
        start = int(spec[:-1])
    except ValueError:
        return None
    return start if 0 <= start else None

class Handler(BaseHTTPRequestHandler):
    server_version = "flightframe"
    timeout = 30

    def __init__(self, *args, app, registry, device: DeviceAPI,
                 limiter, **kw):
        self.app = app
        self.registry = registry
        self.device = device
        self.limiter = limiter
        super().__init__(*args, **kw)

    def log_message(self, fmt, *args):
        pass

    # -- identity ---------------------------------------------------------
    #
    # Tenant identity comes from exactly two places: the session cookie for
    # humans, the bearer token for frames. Nothing a client sends in a path,
    # query, or body ever selects a tenant.

    def _session(self):
        cookie = self.headers.get("Cookie") or ""
        token = ""
        for part in cookie.split(";"):
            name, _, value = part.strip().partition("=")
            if name == SESSION_COOKIE:
                token = value
        return self.registry.session_user(token) if token else None

    def _tenant_ctx(self, user):
        """Per-request tenant context: settings + the Path-scoped helpers."""
        settings = config.for_tenant(self.app, user["tenant"])
        return settings, Selection(settings.data_dir)

    def _engine(self) -> tracking.Engine:
        """The tracker, for the two things a person can do to it from the
        dashboard: start a flight by hand and stop one. Everything else is
        the renderer's."""
        client = flightaware.Client(
            self.app.flightaware_key, self.app.data_dir, self.app.user_agent,
            cap_usd=self.app.flightaware_cap_usd)
        return tracking.Engine(tracking.Store(self.app.data_dir), client,
                               self.registry)

    def _untrack(self, user) -> dict:
        """Stop what this tenant's frame is tracking. A flight typed in
        here stops for this frame alone. A flight from the list is shared
        with every frame that follows the list, so only the list's owner
        may end it."""
        tenant = user["tenant"]
        engine = self._engine()
        session = tracking.for_tenant(engine.store, self.registry, tenant)
        if session is None:
            return {"ok": True, "message": "Nothing was being tracked."}
        if not session.manual and session.owner != tenant["id"]:
            return {"ok": False, "message":
                    f"{session.label} is on the traveller's flight list; it "
                    "leaves the frame by itself half an hour after landing."}
        engine.stop(session.key, "stopped from the dashboard")
        return {"ok": True, "message": "Tracking stopped."}

    def _deny(self, status: int = 401) -> None:
        if self.command == "GET" and not self.path.startswith("/api"):
            self.send_response(303)
            self.send_header("Location", "/login")
            self.end_headers()
        else:
            self._json({"ok": False, "message": "sign in required"}, status)

    def _origin_ok(self) -> bool:
        return auth.origin_ok(self.headers, set(self.app.app_hosts))

    def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload: dict, status: int = 200) -> None:
        self._send(json.dumps(payload).encode("utf-8"), "application/json", status)

    def _reply(self, user, payload: dict) -> None:
        """Answer a dashboard action. The page is in the tenant's language,
        so what the server says back to it is too."""
        if payload.get("message"):
            payload = {**payload, "message": in_language(
                payload["message"], user["tenant"].get("lang"))}
        self._json(payload)

    # -- GET --------------------------------------------------------------

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]

        # public routes: nothing tenant-shaped is reachable without identity
        if path == "/login":
            self._send(pages.LOGIN_PAGE.encode(), "text/html; charset=utf-8")
            return
        if path == "/manifest.json":
            self._json(MANIFEST)
            return
        if path in ("/icon-192.png", "/icon-512.png", "/apple-touch-icon.png",
                    "/favicon.ico", "/favicon.png"):
            self._send(_icon(512 if "512" in path else 192), "image/png")
            return
        if path == "/healthz":
            # Health means the whole promise, not just this process: a frame
            # that has not polled in a day is a dark frame on someone's wall.
            # Folding staleness in here lets ONE external uptime check watch
            # both failure modes. Tenants with no device yet don't count.
            import time as _time
            stale = []
            for device in self.registry.devices_all():
                last = device.get("last_seen") or 0
                if _time.time() - last > 24 * 3600:
                    stale.append(device["tenant_id"])
            if stale:
                self._json({"ok": False, "stale_frames": stale}, status=500)
            else:
                self._json({"ok": True})
            return

        # device routes authenticate with the bearer token inside DeviceAPI
        if path.startswith(f"{DEVICE_PREFIX}/img/"):
            self._device_image(Path(path).name)
            return
        if path.startswith(f"{DEVICE_PREFIX}/fw/"):
            self._device_firmware(Path(path).name)
            return
        if path == f"{DEVICE_PREFIX}/display":
            self._device_display()
            return

        # everything else needs a session — fail closed
        user = self._session()
        if user is None:
            self._deny()
            return
        if path in ("/", "/index.html"):
            lang = "it" if user["tenant"].get("lang") == "it" else "en"
            page = PAGE.replace("__DESIGNS__", json.dumps(DESIGNS))
            page = page.replace("__LANG__", lang)
            page = page.replace("<!--SETTINGS-->", pages.SETTINGS_SNIPPET)
            self._send(page.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/api/state":
            self._json(self._state(user))
        elif path == "/api/flights":
            # A follower tenant reads AND edits the followed tenant's
            # list: the family frame's login manages the same flights the
            # traveller sees. follows_flights_of is admin-set (CLI only),
            # never dashboard-editable, so this grants nothing to friends.
            self._json({"flights": self.registry.flights_for(
                user["tenant"]["id"], resolve_follow=True,
                include_done=True),
                "own": True})
        elif path == "/api/settings":
            tenant = user["tenant"]
            self._json({k: tenant[k] for k in
                        ("label", "lat", "lon", "units",
                         "refresh_minutes", "awake_from", "awake_until", "tz")})
        elif path.startswith("/img/"):
            self._image(user, Path(path).name)
        else:
            self._send(b"not found", "text/plain", 404)

    def _image(self, user, name: str) -> None:
        if name not in {f"{d[0]}.png" for d in DESIGNS}:
            self._send(b"not found", "text/plain", 404)
            return
        target = self.app.tenant_out(user["tenant"]["id"]) / name
        if not target.exists():
            self._send(b"not rendered yet", "text/plain", 404)
            return
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        self._send(target.read_bytes(), ctype)

    def do_HEAD(self) -> None:
        """Headers only.

        The Gateway dashboard pings every service with a HEAD request to drive
        its status dot. BaseHTTPRequestHandler answers 501 for anything it does
        not implement, which the dashboard's no-cors fetch cannot distinguish
        from a healthy reply — so the dot would read green even with the
        service broken.
        """
        path = self.path.split("?", 1)[0]
        ok = (path in ("/", "/index.html", "/manifest.json", "/api/state")
              or path.startswith("/img/") or path.endswith(".png"))
        self.send_response(200 if ok else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8"
                         if ok else "text/plain")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    # -- device protocol ---------------------------------------------------

    def _token(self) -> str:
        auth = self.headers.get("Authorization") or ""
        return auth[7:].strip() if auth.lower().startswith("bearer ") else ""

    def _base_url(self) -> str:
        host = self.headers.get("Host") or "127.0.0.1"
        # Behind Caddy the socket is plain HTTP but the frame must be given
        # back an https URL, or its next download breaks the CA rule.
        proto = self.headers.get("X-Forwarded-Proto") or "http"
        return f"{proto}://{host}"

    def _device_display(self) -> None:
        headers = {k.lower(): v for k, v in self.headers.items()}
        status, payload = self.device.display(self._token(), headers,
                                              self._base_url())
        if status == 200:
            # Which frame, what it was given and why: without the tenant
            # this line could not tell two frames apart.
            print(f"frame[{payload.pop('_tenant', '?')}] -> "
                  f"{payload['_design']} ({payload['_why']}), "
                  f"sleep {payload['sleep_s']}s", flush=True)
        self._json(payload, status)

    def _device_firmware(self, name: str) -> None:
        if not name.endswith(".bin"):
            self._send(b"not found", "text/plain", 404)
            return
        data = self.device.firmware_by_hash(name[:-4])
        if data is None:
            self._send(b"unknown firmware", "text/plain", 404)
            return
        self._send(data, "application/octet-stream")

    def _device_image(self, name: str) -> None:
        if not name.endswith(".bin"):
            self._send(b"not found", "text/plain", 404)
            return
        data = self.device.image_by_hash(self._token(), name[:-4])
        if data is None:
            # The poster changed between the display call and the download.
            # The frame treats any non-200 as a failed wake and retries, which
            # is exactly right — it will pick up the new hash next time.
            self._send(b"unknown image", "text/plain", 404)
            return
        # Resumable: a frame on a flaky access point (the family's stalled
        # every transfer after 60–400 KB) asks for the rest with a Range
        # header instead of starting the 960 KB over. Only the open-ended
        # "bytes=START-" form the firmware sends is honoured; anything
        # else gets the whole image, which is always a correct answer.
        start = _range_start(self.headers.get("Range"), len(data))
        if start is None:
            self.send_response(200)
            self.send_header("Accept-Ranges", "bytes")
        elif start >= len(data):
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{len(data)}")
            data = b""
        else:
            self.send_response(206)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range",
                             f"bytes {start}-{len(data) - 1}/{len(data)}")
            data = data[start:]
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    # -- POST -------------------------------------------------------------

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length < 0:
                # int("-1") slips past the > MAX_BODY guard, and read(-1)
                # blocks until EOF — a slow-loris on kept-alive sockets.
                self._json({"ok": False, "message": "bad length"}, 400)
                return
            if length > MAX_BODY:
                self._json({"ok": False, "message": "body too large"}, 413)
                return
            body = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            body = {}
        if not isinstance(body, dict):
            # A bare int/list/string is valid JSON but every handler calls
            # body.get(...); coerce to empty so none of them raise.
            body = {}

        # device routes: bearer-token identity, no cookies, no Origin check
        if path == f"{DEVICE_PREFIX}/setup":
            status, payload = self.device.setup(body)
            print(f"frame setup: {payload.get('error') or 'token issued'}",
                  flush=True)
            self._json(payload, status)
            return
        if path == f"{DEVICE_PREFIX}/log":
            status, payload = self.device.log(self._token(), body)
            self._json(payload, status)
            return

        # login: public, rate-limited, no session yet
        if path == "/login":
            # The socket peer only. CF-Connecting-IP is client-supplied and
            # this hostname is DNS-only (no Cloudflare in front to set it
            # authentically), so trusting it would let one attacker mint a
            # fresh limiter bucket per request and brute-force freely.
            ip = self.client_address[0]
            if not self.limiter.allow(ip):
                self._json({"ok": False, "message": "too many attempts; "
                            "try again in a few minutes"}, 429)
                return
            record = self.registry.user_by_email(str(body.get("email", "")))
            password = str(body.get("password", ""))
            if not record:
                # Spend the same scrypt time on a miss, so response latency
                # cannot distinguish a registered email from an unknown one.
                auth.verify_password(password, auth.DUMMY_HASH)
            if record and auth.verify_password(password, record["pw_hash"]):
                token = self.registry.session_create(record["id"])
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header(
                    "Set-Cookie",
                    f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; "
                    f"Secure; SameSite=Lax; Max-Age={30*86400}")
                out = json.dumps({"ok": True}).encode()
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
            else:
                self._json({"ok": False, "message": "wrong email or password"},
                           401)
            return

        # everything below changes tenant state: session + Origin required
        user = self._session()
        if user is None:
            self._deny()
            return
        if not self._origin_ok():
            self._json({"ok": False, "message": "cross-origin request "
                        "refused"}, 403)
            return
        settings, selection = self._tenant_ctx(user)

        if path == "/logout":
            cookie = self.headers.get("Cookie") or ""
            for part in cookie.split(";"):
                name, _, value = part.strip().partition("=")
                if name == SESSION_COOKIE:
                    self.registry.session_destroy(value)
            self._json({"ok": True})
        elif path == "/api/track":
            flight, message = self._engine().start_manual(
                user["tenant"]["id"], str(body.get("flight", "")))
            self._reply(user, {"ok": flight is not None, "message": message})
        elif path == "/api/design":
            ok, message = selection.set(str(body.get("design", "")))
            self._reply(user, {"ok": ok, "message": message})
        elif path == "/api/untrack":
            self._reply(user, self._untrack(user))
        elif path == "/api/settings":
            self._reply(user, self._save_settings(user, body))
        elif path == "/api/flights":
            self._reply(user, self._save_flight(user, body))
        elif path == "/api/flights/delete":
            try:
                fid = int(body.get("id") or 0)
            except (TypeError, ValueError):
                fid = 0
            self._json({"ok": self.registry.flight_delete(
                self._flights_tenant(user), fid)})
        else:
            self._json({"ok": False, "message": "unknown endpoint"}, 404)

    def _flights_tenant(self, user) -> str:
        """Whose flight list this login manages: the followed tenant's when
        following (the family frame edits the traveller's own list)."""
        return (user["tenant"].get("follows_flights_of")
                or user["tenant"]["id"])

    def _save_flight(self, user, body: dict) -> dict:
        import re as _re
        from datetime import date as _date
        # Tickets and airline apps print "F9 2538"; the space is not part
        # of the flight number.
        flight_no = _re.sub(r"\s+", "", str(body.get("flight_no", "")).upper())
        if not _re.fullmatch(r"[A-Z0-9]{3,8}", flight_no):
            return {"ok": False, "message":
                    "flight number as printed on the ticket, e.g. BA117"}
        try:
            when = _date.fromisoformat(str(body.get("date", "")))
        except ValueError:
            return {"ok": False, "message": "date must be YYYY-MM-DD"}
        if when < _date.today():
            return {"ok": False, "message": "that date is in the past"}
        extra = {}
        if body.get("dep_time"):
            if not _re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d",
                                 str(body["dep_time"])):
                return {"ok": False, "message": "departure time must be HH:MM"}
            extra["dep_time"] = str(body["dep_time"])
        for key, cap in (("origin", 32), ("destination", 32),
                         ("aircraft", 32), ("note", 80)):
            if body.get(key):
                extra[key] = str(body[key]).strip()[:cap]
        if not (extra.get("origin") and extra.get("destination")):
            # Route is keyless and near-static: fill it from the flight
            # number so nobody has to know their IATA codes.
            from . import schedule
            auto = schedule.route_autofill(flight_no, self.app.cache_dir,
                                           self.app.user_agent)
            for key in ("origin", "destination"):
                extra.setdefault(key, auto.get(key))
            extra = {k: v for k, v in extra.items() if v}
        fid = self.registry.flight_add(self._flights_tenant(user), flight_no,
                                       when.isoformat(), **extra)
        return {"ok": True, "id": fid}

    def _save_settings(self, user, body: dict) -> dict:
        """Validate every field the dashboard can send. The browser mirrors
        these rules for friendliness; this is the enforcement."""
        import re
        fields: dict = {}
        try:
            for key in ("lat", "lon"):
                if key in body:
                    fields[key] = float(body[key])
                    if fields[key] != fields[key]:      # NaN
                        raise ValueError(f"{key} is not a number")
            if "lat" in fields and not (-90 <= fields["lat"] <= 90):
                raise ValueError("latitude must be between -90 and 90")
            if "lon" in fields and not (-180 <= fields["lon"] <= 180):
                raise ValueError("longitude must be between -180 and 180")
            if "refresh_minutes" in body:
                v = int(body["refresh_minutes"])
                if not (3 <= v <= 360):
                    raise ValueError("refresh must be 3–360 minutes")
                fields["refresh_minutes"] = v
            if "label" in body:
                label = str(body["label"]).strip()
                if not (1 <= len(label) <= 40):
                    raise ValueError("label must be 1–40 characters")
                fields["label"] = label
            for key in ("awake_from", "awake_until"):
                if key in body:
                    v = str(body[key])
                    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
                        raise ValueError(f"{key.replace('_', ' ')} must be HH:MM")
                    fields[key] = v
            if ("awake_from" in fields) != ("awake_until" in fields):
                raise ValueError("set both awake times together")
            if "awake_from" in fields and fields["awake_from"] >= fields["awake_until"]:
                raise ValueError("awake window must start before it ends")
            if "units" in body:
                if body["units"] not in ("metric", "aviation"):
                    raise ValueError("units must be metric or aviation")
                fields["units"] = body["units"]
            if "tz" in body:
                from zoneinfo import ZoneInfo
                tz = str(body["tz"]).strip()
                try:
                    ZoneInfo(tz)
                except Exception:
                    raise ValueError(f"unknown timezone {tz!r} — use an IANA "
                                     "name like Europe/London") from None
                fields["tz"] = tz
        except ValueError as exc:
            return {"ok": False, "message": str(exc)}
        except (TypeError, KeyError):
            return {"ok": False, "message": "malformed settings payload"}
        self.registry.tenant_update(user["tenant"]["id"], fields)
        return {"ok": True}

    # -- state ------------------------------------------------------------

    def _state(self, user) -> dict:
        settings, selection = self._tenant_ctx(user)
        out_dir = settings.out_dir
        now = time.time()
        designs = []
        for entry in _REGISTRY:
            png = out_dir / f"{entry.name}.png"
            row = {"name": entry.name, "on_demand": entry.on_demand, "exists": False}
            if png.exists():
                st = png.stat()
                row.update(exists=True, mtime=int(st.st_mtime),
                           age=max(0.0, now - st.st_mtime),
                           clock=datetime.fromtimestamp(st.st_mtime).strftime("%H:%M:%S"),
                           kb=round(st.st_size / 1024))
            designs.append(row)

        tracked = None
        flight = tracking.for_tenant(tracking.Store(self.app.data_dir),
                                     self.registry, user["tenant"], now)
        if flight is not None:
            view = flight.view(now)
            o = flight.place("origin").get("iata") or "???"
            d = flight.place("destination").get("iata") or "???"
            tracked = {
                "label": flight.label,
                "route": f"{o} to {d}",
                "status": view.phase,
                "status_text": STATUS_TEXT.get(view.phase, view.phase)
                + (" (estimated)" if view.estimated else ""),
                "estimated": view.estimated,
                "progress": view.progress,
                "eta_minutes": view.eta_minutes,
                "panel_interval_s": view.panel_interval_s,
            }

        return {"designs": designs, "label": user["tenant"]["label"],
                "tracking": tracked,
                "selected": selection.current(),
                "showing": selection.effective(tracked is not None),
                "selectable": selection.selectable()}


def serve(app, registry, host: str, port: int) -> None:
    device = DeviceAPI(app, registry)
    handler = partial(Handler, app=app, registry=registry, device=device,
                      limiter=auth.LoginLimiter())
    httpd = ThreadingHTTPServer((host, port), handler)
    shown = "localhost" if host in ("127.0.0.1", "localhost") else host
    print(f"flightframe on http://{shown}:{port} "
          f"({len(registry.tenants(status=None))} tenants)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
