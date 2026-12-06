"""Local gallery and control panel, installable to an iOS home screen.

Stdlib only. It serves whatever is currently in the output directory — the
renderer writes there on its own schedule and this just reflects it, so neither
needs to know about the other.

Installable as a PWA: Share → Add to Home Screen on iOS gives it an icon and a
full-screen launch with no browser chrome, which is close enough to a native
app for a thing that lives on your wall. A real Swift app would buy push
notifications and widgets, and cost weeks.

The page polls a small JSON endpoint and swaps an <img> only when that design's
mtime has actually changed, so it updates without the whole page flickering.

Note: `serve --host 0.0.0.0` means anything on your network can change which
flight is tracked. That is fine on a home LAN and wrong on a shared one.
"""
from __future__ import annotations

import io
import json
import mimetypes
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
<html lang="en"><head>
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
  .tracked-phase.down { color:var(--bad); }
  .tracked-meta {
    margin-top:6px; font-size:13px; color:var(--muted);
    font-family:var(--mono); font-variant-numeric:tabular-nums;
  }
  .prog { margin-top:10px; height:4px; background:var(--line); overflow:hidden; }
  .prog i { display:block; height:100%; background:var(--good); transition:width .3s; }
  .prog i.gap { background:var(--warn); }
  .prog i.down { background:var(--bad); }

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
    <div class="status-line" id="status">Loading&hellip;</div>
    <button id="logout" type="button" title="Sign out of this browser">Sign out</button>
  </div>
</header>

<main class="wrap">
  <div class="layout">
    <aside class="stage" aria-label="Live frame preview">
      <div class="stage-head">
        <span class="eyebrow">On the wall</span>
        <span class="stage-state" id="stage_state">Loading&hellip;</span>
      </div>
      <div class="bezel">
        <div class="mat">
          <a class="glass missing" id="stage_link" target="_blank" rel="noopener">
            <span id="stage_img_wrap">Waiting for first render&hellip;</span>
          </a>
        </div>
      </div>
      <div class="seg" id="stage_tabs" hidden role="tablist" aria-label="Rendered posters"></div>
      <div class="stage-meta">
        <span id="stage_stamp">&mdash;</span>
        <a id="stage_open" target="_blank" rel="noopener" hidden>Open full PNG &rarr;</a>
      </div>
    </aside>

    <div class="workspace">
      <section class="panel" id="picker-panel" hidden>
        <div class="panel-head">
          <h2>Poster mode</h2>
          <span class="sub" id="picknote"></span>
        </div>
        <div id="picker"></div>
      </section>

      <section class="panel" id="track-panel">
        <div class="panel-head">
          <h2>Track a flight</h2>
          <span class="sub">Takes over the frame until 30 min after landing</span>
        </div>
        <div id="tracked"></div>
        <div class="row">
          <input id="flight" placeholder="BA117" autocapitalize="characters"
                 autocomplete="off" autocorrect="off" spellcheck="false"
                 enterkeyhint="go" aria-label="Flight number">
          <button class="primary" id="go" type="button">Track flight</button>
          <button class="danger" id="stop" type="button" hidden>Stop tracking</button>
        </div>
        <div class="note" id="note">Enter a flight number to follow it live right away, or add upcoming flights below so tracking starts automatically.</div>
      </section>

      <!--SETTINGS-->
    </div>
  </div>
</main>

<footer class="colophon">
  <span>FlightFrame &middot; 13.3&Prime; six-colour e-paper</span>
  <span id="footer_status">Updates automatically</span>
</footer>

<script>
const DESIGNS = __DESIGNS__;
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
  if (s < 60) return Math.round(s) + 's ago';
  if (s < 3600) return Math.round(s / 60) + ' min ago';
  return Math.round(s / 3600) + ' h ago';
}

document.getElementById('logout').onclick = async () => {
  try {
    await fetch('/logout', {method:'POST',
      headers:{'Content-Type':'application/json'}, body:'{}'});
  } finally { location.href = '/login'; }
};

async function sendTo(path, body, target) {
  target.className = 'note';
  target.textContent = 'Working…';
  try {
    const r = await fetch(path, {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify(body || {})
    });
    const d = await r.json();
    target.textContent = d.message || '';
    target.className = d.ok ? 'note ok' : 'note err';
    poll();
  } catch (e) {
    target.className = 'note err';
    target.textContent = 'Could not reach the server.';
  }
}

document.getElementById('go').onclick = () =>
  sendTo('/api/track', {flight: document.getElementById('flight').value}, noteEl);
stopBtn.onclick = () => sendTo('/api/untrack', {}, noteEl);
document.getElementById('flight').addEventListener('keydown', e => {
  if (e.key === 'Enter') document.getElementById('go').click();
});

function drawPicker(state) {
  const panel = document.getElementById('picker-panel');
  const p = document.getElementById('picker');
  const multi = (state.selectable || []).length > 1;
  panel.hidden = !multi;
  if (!multi) return;
  if (p.dataset.built !== 'yes') {
    p.innerHTML = '<button data-design="flight" disabled>Tracked flight</button>' +
      state.selectable.map(n => {
        const d = DESIGNS.find(x => x[0] === n);
        return '<button type="button" data-design="' + esc(n) + '">' + esc(d ? d[1] : n) + '</button>';
      }).join('');
    p.dataset.built = 'yes';
    p.querySelectorAll('button:not([disabled])').forEach(b =>
      b.onclick = () => sendTo('/api/design', {design: b.dataset.design},
                               document.getElementById('picknote')));
  }
  const flightBtn = p.querySelector('[data-design="flight"]');
  flightBtn.hidden = !state.tracking;
  p.querySelectorAll('button').forEach(b => {
    const isShowing = b.dataset.design === state.showing;
    const isNext = !!state.tracking && b.dataset.design === state.selected;
    b.className = isShowing ? 'on' : (isNext ? 'next' : '');
  });
  const sel = DESIGNS.find(x => x[0] === state.selected);
  document.getElementById('picknote').textContent = state.tracking
    ? state.tracking.label + ' is on the frame; returns to ' + (sel ? sel[1] : state.selected) + ' after landing.'
    : 'Shown until you pick another design.';
}

function renderTracked(t) {
  stopBtn.hidden = !t;
  if (!t) { trackedEl.innerHTML = ''; return; }
  const cls = t.status === 'airborne' ? (t.estimated ? 'gap' : 'air')
            : t.status === 'landed' ? 'down' : '';
  const bits = [];
  if (t.progress != null) bits.push(Math.round(t.progress * 100) + '% flown');
  if (t.eta_minutes != null && t.status !== 'landed') {
    const m = Math.round(t.eta_minutes);   // round first: 179.6 is 3h 00m, not 2h 60m
    bits.push(m < 60 ? m + ' min left'
      : Math.floor(m / 60) + 'h ' + String(m % 60).padStart(2, '0') + 'm left');
  }
  if (t.panel_interval_s) bits.push('wakes every ' + Math.round(t.panel_interval_s / 60) + ' min');
  const route = String(t.route || '').replace(' to ', ' → ');
  const pct = t.status === 'landed' ? 100 : Math.max(2, Math.min(100, Math.round((t.progress || 0) * 100)));
  trackedEl.innerHTML =
    '<div class="tracked-box">' +
      '<div class="tracked-top">' +
        '<div class="tracked-id"><b>' + esc(t.label) + '</b><span class="tracked-route">' + esc(route) + '</span></div>' +
        '<span class="tracked-phase ' + cls + '">' + esc(t.status_text) + '</span>' +
      '</div>' +
      (bits.length ? '<div class="tracked-meta">' + esc(bits.join(' · ')) + '</div>' : '') +
      (t.status !== 'scheduled' ? '<div class="prog"><i class="' + cls + '" style="width:' + pct + '%"></i></div>' : '') +
    '</div>';
}

function drawStage(state) {
  const existing = (state.designs || []).filter(d => d.exists);
  if (!existing.length) {
    stageState.textContent = 'No poster yet';
    stageLink.className = 'glass missing';
    stageWrap.textContent = 'Waiting for the first render…';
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
  const meta = DESIGNS.find(x => x[0] === cur.name);
  // The tracked-flight poster stays on disk after its flight is over: with
  // nothing tracked it is the last flight, not something waiting its turn.
  const titleOf = d => {
    const m = DESIGNS.find(x => x[0] === d.name);
    return d.on_demand && !state.tracking ? 'Last tracked flight' : (m ? m[1] : d.name);
  };
  const title = titleOf(cur);
  stageState.textContent = cur.name === state.showing ? 'Showing now · ' + title
    : (cur.on_demand && !state.tracking ? 'Not on the frame · ' + title : 'Standby · ' + title);
  const href = '/img/' + encodeURIComponent(cur.name) + '.png?v=' + cur.mtime;
  stageLink.href = href;
  stageOpen.href = href;
  stageOpen.hidden = false;
  if (seen._stageKey !== cur.name + ':' + cur.mtime) {
    seen._stageKey = cur.name + ':' + cur.mtime;
    stageLink.className = 'glass';
    stageWrap.innerHTML = '<img alt="' + esc(title) + ' poster preview" src="' + href + '">';
  }
  stageStamp.textContent = cur.clock + ' · ' + ago(cur.age) + ' · ' + cur.kb + ' kB';

  stageTabs.hidden = existing.length < 2;
  // Rebuilt only when something changed: redrawing every poll would take
  // keyboard focus off the tab the reader is on.
  const tabsKey = existing.map(d => d.name).join(',') + '|' + cur.name + '|' +
                  state.showing + '|' + !!state.tracking;
  if (existing.length >= 2 && seen._tabsKey !== tabsKey) {
    seen._tabsKey = tabsKey;
    stageTabs.innerHTML = existing.map(d => {
      const label = titleOf(d) + (d.name === state.showing ? ' (live)' : '');
      const on = d.name === cur.name;
      return '<button type="button" role="tab" aria-selected="' + on + '" class="' + (on ? 'on' : '') + '" data-p="' + esc(d.name) + '">' + esc(label) + '</button>';
    }).join('');
    stageTabs.querySelectorAll('button').forEach(b => {
      b.onclick = () => { activePreview = b.dataset.p; if (lastState) drawStage(lastState); };
    });
  }
}

async function poll() {
  let state;
  try { state = await (await fetch('/api/state', {cache:'no-store'})).json(); }
  catch (e) {
    statusEl.innerHTML = '<span class="cold">Server unreachable</span>';
    return;
  }
  lastState = state;
  renderTracked(state.tracking);
  drawPicker(state);
  drawStage(state);

  let newest = Infinity;
  for (const d of state.designs) {
    if (d.exists && !d.on_demand) newest = Math.min(newest, d.age);
  }
  const cls = newest < 150 ? '' : (newest < 900 ? 'stale' : 'cold');
  const stamp = newest === Infinity ? 'no renders yet' : 'updated ' + ago(newest);
  statusEl.innerHTML = esc(state.label) + ' · <span class="' + cls + '">' + esc(stamp) + '</span>';
  footerStatusEl.textContent = state.label + ' · ' + stamp;
}

poll();
setInterval(poll, 5000);
</script></body></html>"""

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
            page = PAGE.replace("__DESIGNS__", json.dumps(DESIGNS))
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
            self._json({"ok": flight is not None, "message": message})
        elif path == "/api/design":
            ok, message = selection.set(str(body.get("design", "")))
            self._json({"ok": ok, "message": message})
        elif path == "/api/untrack":
            self._json(self._untrack(user))
        elif path == "/api/settings":
            self._json(self._save_settings(user, body))
        elif path == "/api/flights":
            self._json(self._save_flight(user, body))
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
