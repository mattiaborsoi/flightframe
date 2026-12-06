"""The sign-in page, and the flight list and settings panels of the dashboard.

The dashboard's own page (PAGE) and its string table for both languages
are in web.py; the panels here are mounted into it and use its helpers.
"""

LOGIN_PAGE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#F4F2EC" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#131312" media="(prefers-color-scheme: dark)">
<link rel="icon" type="image/png" href="/favicon.png">
<title>FlightFrame — Sign in</title>
<style>
  :root {
    color-scheme: light dark;
    --bg:#F4F2EC; --surface:#FAF9F5; --input:#FFFFFF; --fg:#181816;
    --muted:#5C5951; --line:#DDD9CE; --accent:#2F4B7C; --accent-h:#243B63;
    --bad:#9E3B32; --ink:#1B1B1B;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg:#131312; --surface:#1B1B19; --input:#141413; --fg:#ECEAE3;
      --muted:#9A968B; --line:#2F2E2A; --accent:#7CA0D8; --accent-h:#96B5E4;
      --bad:#E07B72; --ink:#ECEAE3;
    }
  }
  * { box-sizing:border-box; }
  body {
    margin:0; min-height:100svh; display:grid; place-items:center;
    padding:max(24px, env(safe-area-inset-top)) 20px max(24px, env(safe-area-inset-bottom));
    background:var(--bg); color:var(--fg);
    font:15px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    -webkit-font-smoothing:antialiased;
  }
  .card {
    width:min(400px, 100%); background:var(--surface);
    border:1px solid var(--line); border-radius:4px; overflow:hidden;
  }
  /* Six hardware inks of the Spectra 6 glass */
  .inks { display:flex; height:5px; }
  .inks i { flex:1; }
  .inks i:nth-child(1){background:#1B1B1B} .inks i:nth-child(2){background:#9E3B32}
  .inks i:nth-child(3){background:#C9A227} .inks i:nth-child(4){background:#3F6B4A}
  .inks i:nth-child(5){background:#2F4B7C} .inks i:nth-child(6){background:#DAD8CE}
  .inner { padding:32px 28px 28px; }
  .brand { display:flex; align-items:center; gap:14px; margin-bottom:10px; }
  .brand img { width:40px; height:40px; border-radius:8px; border:1px solid var(--line); }
  h1 { font-size:24px; font-weight:700; margin:0; letter-spacing:-0.02em; }
  p.sub { color:var(--muted); margin:0 0 26px; font-size:14px; line-height:1.5; }
  label {
    display:block; font-size:12px; font-weight:600; color:var(--muted);
    margin:16px 0 6px; letter-spacing:0.02em;
  }
  input {
    width:100%; font-family:inherit; font-size:16px; line-height:1.4; padding:11px 13px;
    border:1px solid var(--line); border-radius:3px;
    background:var(--input); color:var(--fg); transition:border-color .15s;
  }
  input:focus { outline:2px solid var(--accent); outline-offset:-1px; border-color:var(--accent); }
  button {
    margin-top:24px; width:100%; font-family:inherit; font-size:15px; font-weight:600;
    padding:12px 16px; min-height:44px; border:none; border-radius:3px;
    background:var(--ink); color:var(--surface); cursor:pointer;
    transition:background-color .15s, transform .1s;
  }
  button:hover { background:var(--accent); color:#fff; }
  button:focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
  button:active { transform:scale(.99); }
  button[disabled] { opacity:.6; cursor:wait; }
  .err { color:var(--bad); font-size:13.5px; min-height:20px; margin-top:12px; }
  footer {
    margin-top:20px; padding-top:16px; border-top:1px solid var(--line);
    color:var(--muted); font-size:12.5px; text-align:center;
  }
</style></head><body>
<form class="card" id="f">
  <div class="inks" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i></div>
  <div class="inner">
    <div class="brand">
      <img src="/favicon.png" alt="">
      <h1>FlightFrame</h1>
    </div>
    <p class="sub" id="l_sub">Your upcoming flights, framed on your wall.</p>
    <label for="email" id="l_email">Email</label>
    <input id="email" name="email" type="email" autocomplete="username" required autofocus>
    <label for="pw" id="l_pw">Password</label>
    <input id="pw" name="pw" type="password" autocomplete="current-password" required>
    <button type="submit" id="btn">Sign in</button>
    <div class="err" id="err" role="alert"></div>
    <footer id="l_foot">Invite-only &middot; ask the person who set up your frame</footer>
  </div>
</form>
<script>
const isIt = (navigator.language || "").toLowerCase().startsWith("it");
const L = isIt ? {
  title: "FlightFrame — Accedi",
  sub: "I tuoi prossimi voli, incorniciati alla parete.",
  email: "Email",
  pw: "Password",
  signIn: "Accedi",
  signingIn: "Accesso in corso…",
  failed: "Accesso non riuscito.",
  wrong: "Email o password errati.",
  tooMany: "Troppi tentativi; riprova tra qualche minuto.",
  offline: "Impossibile raggiungere il server.",
  foot: "Solo su invito · chiedi a chi ha configurato la cornice"
} : {
  title: "FlightFrame — Sign in",
  sub: "Your upcoming flights, framed on your wall.",
  email: "Email",
  pw: "Password",
  signIn: "Sign in",
  signingIn: "Signing in…",
  failed: "Sign-in failed.",
  wrong: "Wrong email or password.",
  tooMany: "Too many attempts; try again in a few minutes.",
  offline: "Could not reach the server.",
  foot: "Invite-only · ask the person who set up your frame"
};
if (isIt) {
  document.documentElement.lang = "it";
  document.title = L.title;
  document.getElementById("l_sub").textContent = L.sub;
  document.getElementById("l_email").textContent = L.email;
  document.getElementById("l_pw").textContent = L.pw;
  document.getElementById("btn").textContent = L.signIn;
  document.getElementById("l_foot").textContent = L.foot;
}
const form = document.getElementById("f");
const btn = document.getElementById("btn");
const err = document.getElementById("err");
form.addEventListener("submit", async (e) => {
  e.preventDefault();
  err.textContent = "";
  btn.disabled = true;
  btn.textContent = L.signingIn;
  try {
    const r = await fetch("/login", {
      method:"POST",
      headers:{"Content-Type":"application/json"},
      body: JSON.stringify({email: email.value, password: pw.value})
    });
    const j = await r.json();
    if (j.ok) { location.href = "/"; return; }
    // Nobody is signed in yet, so the server cannot know the language:
    // the two refusals it can give are worded here, by status.
    err.textContent = r.status === 401 ? L.wrong
      : r.status === 429 ? L.tooMany : (j.message || L.failed);
  } catch (ex) {
    err.textContent = L.offline;
  } finally {
    btn.disabled = false;
    btn.textContent = L.signIn;
  }
});
</script></body></html>"""


# Mounted in the dashboard PAGE at its <!--SETTINGS--> slot, inside the
# right-hand column: the flight list, then the frame's settings. It uses
# the page's own theme variables, .panel chrome and esc(). No external
# services: the browser's own position API fills the coordinates.
SETTINGS_SNIPPET = """
<style>
  #flights .table-wrap { overflow-x:auto; margin-bottom:16px; }
  #flights table { width:100%; border-collapse:collapse; }
  #flights th, #flights td {
    text-align:left; padding:10px 12px 10px 0; border-bottom:1px solid var(--line);
    font-size:14px; vertical-align:middle;
  }
  #flights th {
    font-family:var(--mono); font-size:11.5px; color:var(--muted); font-weight:600;
    text-transform:uppercase; letter-spacing:0.05em; white-space:nowrap;
  }
  #flights td.num { font-family:var(--mono); font-variant-numeric:tabular-nums; white-space:nowrap; }
  #flights td.fno { font-family:var(--mono); font-weight:700; white-space:nowrap; }
  #flights td.rt { white-space:nowrap; }
  #flights .f-note {
    font-size:12px; color:var(--muted); margin-top:2px; white-space:normal;
    line-height:1.35; max-width:28ch;
  }
  #flights .tm { color:var(--muted); margin-left:0.6ch; }
  #flights tr.s-tracking td.st { color:var(--good); font-weight:600; }
  #flights tr.s-done td, #flights tr.s-missed td { color:var(--muted); }
  /* A phone has room for four columns: date over time, flight, route and
     the remove button. Aircraft and status wait for a wider screen. */
  @media (max-width:600px) {
    #flights th, #flights td { font-size:13px; padding-right:6px; }
    #flights td.num { font-size:12px; }
    #flights .del { padding:6px 8px; }
    #flights .c-ac, #flights .c-st { display:none; }
    #flights .tm { display:block; margin-left:0; }
    #flights .f-note { max-width:16ch; }
  }
  #flights td.st { font-size:12.5px; color:var(--muted); white-space:nowrap; }
  #flights td.act { text-align:right; padding-right:0; }
  #flights .del {
    padding:6px 10px; min-height:32px; font-size:12.5px; font-weight:500;
    color:var(--muted); border-color:var(--line);
  }
  #flights .del:hover { color:var(--bad); border-color:var(--bad); }
  #flights .del.arm {
    background:var(--bad); border-color:var(--bad); color:#fff; font-weight:600;
  }
  #flights .empty {
    padding:16px; margin-bottom:16px; border:1px dashed var(--line-strong);
    border-radius:3px; color:var(--muted); font-size:13.5px;
  }
  details.past { margin-top:16px; padding-top:14px; border-top:1px solid var(--line); }
  details.past .table-wrap { margin-top:10px; margin-bottom:0; }
  .add-form { display:grid; grid-template-columns:1fr 1fr auto; gap:10px; align-items:end; }
  @media (max-width:600px) { .add-form { grid-template-columns:1fr 1fr; } .add-form .add-btn { grid-column:1 / -1; } }
  .f-group label { display:block; font-size:12px; font-weight:600; color:var(--muted); margin-bottom:4px; }
  .f-group input, .f-group select { width:100%; }
  #f_no { font-family:var(--mono); text-transform:uppercase; font-weight:600; }
  details.more { margin-top:12px; }
  details.more summary {
    font-size:13px; font-weight:600; color:var(--accent); cursor:pointer;
    user-select:none; list-style:none;
  }
  details.more summary::-webkit-details-marker { display:none; }
  details.more summary::before { content:"+ "; font-family:var(--mono); }
  details.more[open] summary::before { content:"− "; }
  .more-grid {
    margin-top:12px; display:grid; grid-template-columns:repeat(3, 1fr); gap:10px;
  }
  @media (max-width:600px) { .more-grid { grid-template-columns:1fr 1fr; } }
  .more-grid .span2 { grid-column:span 2; }
  @media (max-width:600px) { .more-grid .span2 { grid-column:1 / -1; } }

  #settings .fields { display:grid; grid-template-columns:1fr 1fr; gap:16px 20px; }
  #settings .field.wide { grid-column:1 / -1; }
  @media (max-width:600px) { #settings .fields { grid-template-columns:1fr; } #settings .field.wide { grid-column:auto; } }
  #settings label { display:block; font-size:13px; font-weight:600; margin-bottom:2px; }
  #settings .tip { display:block; font-size:12.5px; color:var(--muted); line-height:1.45; margin-bottom:7px; }
  #settings input, #settings select { width:100%; }
  #settings input:invalid { border-color:var(--bad); }
  #settings .pair { display:flex; gap:10px; align-items:center; }
  #settings .pair input { flex:1 1 0; }
  #settings .pair button { flex:0 0 auto; }
  #settings .actions { margin-top:18px; display:flex; flex-wrap:wrap; gap:12px; align-items:center; }
</style>

<section class="panel" id="flights">
  <div class="panel-head">
    <h2 id="fl_title" data-i18n="flights_heading">Flights</h2>
    <span class="sub" data-i18n="flights_sub">Automatically tracked on departure day</span>
  </div>
  <div class="note" id="fl_follow" hidden data-i18n="flights_follow">This frame shares its flight list with the traveller&rsquo;s account.</div>
  <div class="empty" id="fl_empty" hidden data-i18n="flights_empty">No upcoming flights scheduled. Add a flight number and date below &mdash; the route fills in automatically.</div>
  <div class="table-wrap" id="fl_wrap" hidden>
    <table id="fl_table">
      <thead><tr><th data-i18n="col_date">Date</th><th data-i18n="col_flight">Flight</th><th data-i18n="col_route">Route</th><th class="c-ac" data-i18n="col_aircraft">Aircraft</th><th class="c-st" data-i18n="col_status">Status</th><th></th></tr></thead>
      <tbody id="fl_rows"></tbody>
    </table>
  </div>
  <div id="fl_add">
    <div class="add-form">
      <div class="f-group">
        <label for="f_no" data-i18n="flight_no">Flight number</label>
        <input id="f_no" placeholder="BA117" autocapitalize="characters">
      </div>
      <div class="f-group">
        <label for="f_date" data-i18n="dep_date">Departure date</label>
        <input id="f_date" type="date">
      </div>
      <button class="primary add-btn" id="f_save" type="button" data-i18n="add_flight">Add flight</button>
    </div>
    <details class="more">
      <summary data-i18n="opt_details">Optional details (time, airports, aircraft, note)</summary>
      <div class="more-grid">
        <div class="f-group">
          <label for="f_time" data-i18n="dep_time">Departure time</label>
          <input id="f_time" type="time">
        </div>
        <div class="f-group">
          <label for="f_from" data-i18n="from_iata">From (IATA)</label>
          <input id="f_from" placeholder="LHR" autocapitalize="characters">
        </div>
        <div class="f-group">
          <label for="f_to" data-i18n="to_iata">To (IATA)</label>
          <input id="f_to" placeholder="MXP" autocapitalize="characters">
        </div>
        <div class="f-group">
          <label for="f_aircraft" data-i18n="aircraft">Aircraft</label>
          <input id="f_aircraft" placeholder="A320neo">
        </div>
        <div class="f-group span2">
          <label for="f_note" data-i18n="note_label">Note</label>
          <input id="f_note" placeholder="e.g. Visiting home" data-i18n-placeholder="note_placeholder">
        </div>
      </div>
    </details>
  </div>
  <div class="note" id="fl_msg" data-i18n="fl_hint">Route airports autofill from the flight number when left blank.</div>
  <details class="more past" id="fl_past" hidden>
    <summary id="fl_past_sum"></summary>
    <div class="table-wrap">
      <table>
        <thead><tr><th data-i18n="col_date">Date</th><th data-i18n="col_flight">Flight</th><th data-i18n="col_route">Route</th><th class="c-ac" data-i18n="col_aircraft">Aircraft</th><th class="c-st" data-i18n="col_status">Status</th><th></th></tr></thead>
        <tbody id="fl_past_rows"></tbody>
      </table>
    </div>
  </details>
</section>

<section class="panel" id="settings">
  <div class="panel-head">
    <h2 data-i18n="settings_heading">Frame settings</h2>
    <span class="sub" data-i18n="settings_sub">Applied on the next render and wake</span>
  </div>
  <div class="fields">
    <div class="field">
      <label for="s_label" data-i18n="s_label">Place label</label>
      <span class="tip" data-i18n="s_label_tip">Printed in the poster footer. Use a room or city name, not a street address.</span>
      <input id="s_label" required minlength="1" maxlength="40">
    </div>
    <div class="field">
      <label for="s_units" data-i18n="s_units">Units</label>
      <span class="tip" data-i18n="s_units_tip">Distance, speed, and altitude formatting on the posters.</span>
      <select id="s_units">
        <option value="metric" data-i18n="u_metric">Metric (km / m)</option>
        <option value="aviation" data-i18n="u_aviation">Aviation (nm / ft)</option>
      </select>
    </div>
    <div class="field">
      <label for="s_refresh" data-i18n="s_refresh">Refresh interval (minutes)</label>
      <span class="tip" data-i18n="s_refresh_tip">How often the frame wakes for a fresh poster (3&ndash;360). Longer stretches battery.</span>
      <input id="s_refresh" type="number" required min="3" max="360" step="1">
    </div>
    <div class="field">
      <label for="s_from" data-i18n="s_awake">Awake hours</label>
      <span class="tip" data-i18n="s_awake_tip">Outside this window the frame sleeps on its last poster.</span>
      <div class="pair">
        <input id="s_from" type="time" required aria-label="Awake from" data-i18n-aria="s_from_aria">
        <input id="s_until" type="time" required aria-label="Awake until" data-i18n-aria="s_until_aria">
      </div>
    </div>
    <div class="field wide">
      <label for="s_tz" data-i18n="s_tz">Timezone</label>
      <span class="tip" data-i18n="s_tz_tip">IANA timezone used for awake hours and local timestamps.</span>
      <input id="s_tz" required pattern="[A-Za-z_]+(/[A-Za-z0-9_+\\-]+)+" placeholder="Europe/London" list="s_tzs">
      <datalist id="s_tzs"></datalist>
    </div>
  </div>
  <details class="more">
    <summary data-i18n="s_coords_sum">Frame location coordinates</summary>
    <div class="fields" style="margin-top:12px;">
      <div class="field wide">
        <label for="s_lat" data-i18n="s_coords_lbl">Coordinates (latitude / longitude)</label>
        <span class="tip" data-i18n="s_coords_tip">Where the frame hangs. Fill with browser location or paste decimal coordinates.</span>
        <div class="pair">
          <input id="s_lat" type="number" required min="-90" max="90" step="any" placeholder="Latitude" data-i18n-placeholder="s_lat_ph">
          <input id="s_lon" type="number" required min="-180" max="180" step="any" placeholder="Longitude" data-i18n-placeholder="s_lon_ph">
          <button type="button" id="s_locate" data-i18n="s_locate">Use my location</button>
        </div>
      </div>
    </div>
  </details>
  <div class="actions">
    <button id="s_save" class="primary" type="button" data-i18n="s_save">Save settings</button>
    <span class="note" id="s_msg" style="margin-top:0"></span>
  </div>
</section>

<script>
let lastFlightsPayload = null;
let armedDelete = null;

function s_fail(msg) {
  const el = document.getElementById("s_msg");
  clearTimeout(el._timer);
  el.textContent = msg; el.className = "note err";
  el._timer = setTimeout(() => { el.textContent = ""; el.className = "note"; }, 4500);
}
async function loadSettings() {
  const r = await fetch("/api/settings"); if (!r.ok) return;
  const s = await r.json();
  s_label.value = s.label; s_lat.value = s.lat; s_lon.value = s.lon;
  s_units.value = s.units; s_refresh.value = s.refresh_minutes;
  s_from.value = s.awake_from; s_until.value = s.awake_until; s_tz.value = s.tz;
  try {
    const dl = document.getElementById("s_tzs");
    if (!dl.children.length) {
      for (const z of Intl.supportedValuesOf("timeZone")) {
        const o = document.createElement("option"); o.value = z; dl.appendChild(o);
      }
    }
  } catch (e) {}
}
document.getElementById("s_locate").addEventListener("click", () => {
  if (!navigator.geolocation) { s_fail(T("s_loc_unavail")); return; }
  navigator.geolocation.getCurrentPosition(
    p => { s_lat.value = p.coords.latitude.toFixed(5); s_lon.value = p.coords.longitude.toFixed(5); },
    e => s_fail(T("s_loc_refused", {msg: e.message})),
    {enableHighAccuracy: true, timeout: 10000});
});
document.getElementById("s_save").addEventListener("click", async () => {
  for (const el of document.querySelectorAll("#settings input"))
    if (!el.checkValidity()) {
      // The coordinates sit in a closed disclosure: open it, or the
      // highlighted field is one nobody can see.
      const fold = el.closest("details"); if (fold) fold.open = true;
      s_fail(T("s_check_field")); el.focus(); return;
    }
  if (s_from.value >= s_until.value) { s_fail(T("s_awake_err")); return; }
  const body = {
    label: s_label.value.trim(), lat: parseFloat(s_lat.value), lon: parseFloat(s_lon.value),
    units: s_units.value, refresh_minutes: parseInt(s_refresh.value, 10),
    awake_from: s_from.value, awake_until: s_until.value, tz: s_tz.value.trim()
  };
  const r = await fetch("/api/settings", {
    method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify(body)
  });
  const j = await r.json();
  if (j.ok) {
    const el = document.getElementById("s_msg");
    clearTimeout(el._timer);
    el.textContent = T("s_saved");
    el.className = "note ok";
    el._timer = setTimeout(() => { el.textContent = ""; el.className = "note"; }, 4500);
  } else s_fail(j.message || T("s_save_err"));
});
loadSettings();

function flightStatusLabel(st) {
  const key = "st_" + st;
  return (I18N[curLang] && I18N[curLang][key]) || I18N.en[key] || st;
}

function renderFlightRows(tbody, list, own) {
  tbody.innerHTML = list.map(f => "<tr class='s-" + esc(f.status) + "'>" +
    "<td class='num'>" + esc(fmtDate(f.date)) + (f.dep_time ? "<span class='tm'>" + esc(f.dep_time) + "</span>" : "") + "</td>" +
    "<td class='fno'>" + esc(f.flight_no) + "</td>" +
    "<td class='rt'><div>" + esc(f.origin || "?") + " → " + esc(f.destination || "?") + "</div>" +
      (f.note ? "<div class='f-note'>" + esc(f.note) + "</div>" : "") + "</td>" +
    "<td class='c-ac'>" + esc(f.aircraft || "—") + "</td>" +
    "<td class='st c-st'>" + esc(flightStatusLabel(f.status)) + "</td>" +
    "<td class='act'>" + (own ? "<button type='button' class='del' data-id='" + esc(f.id) + "'>" + esc(T("remove")) + "</button>" : "") + "</td>" +
  "</tr>").join("");
  for (const b of tbody.querySelectorAll(".del")) {
    b.addEventListener("click", async () => {
      if (b.dataset.armed !== "yes") {
        if (armedDelete && armedDelete !== b) {
          clearTimeout(armedDelete._timer);
          armedDelete.dataset.armed = "";
          armedDelete.classList.remove("arm");
          armedDelete.textContent = T("remove");
        }
        armedDelete = b;
        b.dataset.armed = "yes";
        b.classList.add("arm");
        b.textContent = T("confirm_remove");
        b._timer = setTimeout(() => {
          b.dataset.armed = "";
          b.classList.remove("arm");
          b.textContent = T("remove");
          if (armedDelete === b) armedDelete = null;
        }, 4000);
        return;
      }
      clearTimeout(b._timer);
      armedDelete = null;
      await fetch("/api/flights/delete", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body: JSON.stringify({id: parseInt(b.dataset.id, 10)})
      });
      loadFlights();
    });
  }
}

function renderFlightsList() {
  if (!lastFlightsPayload) return;
  const j = lastFlightsPayload;
  armedDelete = null;
  document.getElementById("fl_add").hidden = !j.own;
  document.getElementById("fl_follow").hidden = j.own;
  const active = [];
  const past = [];
  for (const f of j.flights) {
    if (f.status === "done" || f.status === "missed") past.push(f);
    else active.push(f);
  }
  document.getElementById("fl_wrap").hidden = active.length === 0;
  document.getElementById("fl_empty").hidden = active.length > 0;
  renderFlightRows(document.getElementById("fl_rows"), active, j.own);

  const pastBox = document.getElementById("fl_past");
  pastBox.hidden = past.length === 0;
  if (past.length > 0) {
    document.getElementById("fl_past_sum").textContent = T("past_flights", {n: past.length});
    renderFlightRows(document.getElementById("fl_past_rows"), past, j.own);
  }
}

async function loadFlights() {
  const r = await fetch("/api/flights"); if (!r.ok) return;
  lastFlightsPayload = await r.json();
  renderFlightsList();
}
document.getElementById("f_save").addEventListener("click", async () => {
  const body = {
    flight_no: f_no.value.trim(), date: f_date.value, dep_time: f_time.value,
    aircraft: f_aircraft.value, origin: f_from.value, destination: f_to.value, note: f_note.value
  };
  const r = await fetch("/api/flights", {
    method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify(body)
  });
  const j = await r.json();
  const el = document.getElementById("fl_msg");
  clearTimeout(el._timer);
  if (j.ok) {
    el.className = "note ok"; el.textContent = T("fl_added");
    f_no.value = f_date.value = f_time.value = f_aircraft.value =
      f_from.value = f_to.value = f_note.value = "";
    loadFlights();
  } else {
    el.className = "note err"; el.textContent = j.message || T("fl_add_err");
  }
  el._timer = setTimeout(() => { el.className = "note"; el.textContent = T("fl_hint"); }, 4500);
});
loadFlights();
</script>
"""
