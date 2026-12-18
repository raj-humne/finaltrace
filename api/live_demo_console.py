"""A self-contained, zero-install control panel for the two-laptop live demo
(docs/10-LIVE-DEMO.md). Served as one static HTML page with inline JS -
whoever's playing "the insider" opens a URL in any browser, on any device,
logs in on the page itself, and clicks buttons. No Python, no pip install,
no terminal on their machine at all - tools/live_demo_inject.py remains the
scriptable alternative for a rehearsed, timed run; this is the walk-up-and-
click alternative for someone who isn't comfortable with a terminal.

Every button calls the exact same real endpoints
(POST /auth/login, POST /live-demo/inject, POST /live-demo/reset) that the
CLI script and any other client use - this page contains no detection logic
of its own, only fetch() calls with credentials: 'include' so the session
cookie set by /auth/login is sent on every follow-up request.

No external fonts, scripts or images: venue Wi-Fi is often offline or
filtered, and the page must render the same with no internet at all.
"""
from __future__ import annotations

CONSOLE_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SentinelTrace &middot; Live Attack Console</title>
<style>
  :root {
    color-scheme: dark;
    --bg: #070b0e; --panel: #0f161b; --panel-2: #151f26; --raised: #1c2830;
    --line: #243540; --line-2: #2f4552;
    --ink: #eef4f7; --ink-2: #b4c3cb; --muted: #7d8f99;
    --accent: #ff8a3d; --accent-ink: #1a0d03;
    --good: #2fd896; --warn: #ffc23d; --bad: #ff5d5b; --info: #5fb4ff;
    --mono: ui-monospace, "Cascadia Code", "SF Mono", Consolas, Menlo, monospace;
    --sans: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; background: var(--bg); color: var(--ink); }
  body { font: 15px/1.5 var(--sans); min-height: 100vh; -webkit-font-smoothing: antialiased; }
  button, input { font: inherit; color: inherit; }
  .mono { font-family: var(--mono); }
  .hidden { display: none !important; }

  /* ---------- top bar ---------- */
  header {
    display: flex; align-items: center; gap: 16px; flex-wrap: wrap;
    padding: 14px 24px; border-bottom: 1px solid var(--line); background: var(--panel);
    position: sticky; top: 0; z-index: 5;
  }
  .brand { display: flex; align-items: center; gap: 10px; margin-right: auto; }
  .brand svg { flex: none; }
  .brand b { font-size: 16px; letter-spacing: .2px; }
  .brand span { color: var(--muted); font-size: 13px; }
  .pill {
    display: inline-flex; align-items: center; gap: 8px; padding: 5px 11px;
    border: 1px solid var(--line-2); border-radius: 999px; font-size: 12.5px; color: var(--ink-2);
    background: var(--panel-2); white-space: nowrap;
  }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--muted); flex: none; }
  .dot.ok { background: var(--good); box-shadow: 0 0 0 3px rgba(47,216,150,.18); }
  .dot.bad { background: var(--bad); box-shadow: 0 0 0 3px rgba(255,93,91,.18); }
  .linkbtn { background: none; border: none; color: var(--muted); cursor: pointer; font-size: 13px; padding: 4px 2px; }
  .linkbtn:hover { color: var(--ink); }

  .notice {
    max-width: 1240px; margin: 18px auto 0; padding: 0 24px; color: var(--muted); font-size: 12.5px;
  }
  .notice b { color: var(--ink-2); font-weight: 600; }

  /* ---------- layout ---------- */
  main { max-width: 1240px; margin: 0 auto; padding: 16px 24px 48px; }
  .grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.1fr); gap: 18px; align-items: start; }
  @media (max-width: 920px) { .grid { grid-template-columns: 1fr; } header { padding: 12px 16px; } main, .notice { padding-left: 16px; padding-right: 16px; } }

  .panel { background: var(--panel); border: 1px solid var(--line); border-radius: 12px; }
  .panel-h {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    padding: 14px 18px; border-bottom: 1px solid var(--line);
  }
  .panel-h h2 { margin: 0; font-size: 13px; font-weight: 600; letter-spacing: .6px; text-transform: uppercase; color: var(--ink-2); }
  .panel-b { padding: 18px; }

  /* ---------- sign in ---------- */
  .signin { max-width: 400px; margin: 9vh auto 0; }
  .signin h1 { font-size: 22px; margin: 0 0 6px; }
  .signin p { color: var(--muted); margin: 0 0 22px; font-size: 14px; }
  label { display: block; font-size: 12.5px; color: var(--ink-2); margin: 14px 0 6px; }
  input {
    width: 100%; background: var(--panel-2); border: 1px solid var(--line-2); border-radius: 8px;
    padding: 11px 12px; font-size: 15px;
  }
  input:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px rgba(255,138,61,.18); }

  /* ---------- buttons ---------- */
  .btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 8px;
    border-radius: 8px; padding: 11px 16px; font-weight: 600; font-size: 14.5px; cursor: pointer;
    border: 1px solid transparent; transition: background .15s, border-color .15s, opacity .15s;
  }
  .btn:disabled { opacity: .45; cursor: not-allowed; }
  .btn-primary { background: var(--accent); color: var(--accent-ink); }
  .btn-primary:hover:not(:disabled) { background: #ff9c58; }
  .btn-outline { background: var(--panel-2); border-color: var(--line-2); color: var(--ink); }
  .btn-outline:hover:not(:disabled) { border-color: var(--accent); }
  .btn-danger { background: transparent; border-color: rgba(255,93,91,.45); color: #ff8f8d; }
  .btn-danger:hover:not(:disabled) { background: rgba(255,93,91,.08); }
  .btn-block { width: 100%; }
  .btn-sm { padding: 7px 12px; font-size: 13px; }
  .row { display: flex; gap: 10px; flex-wrap: wrap; }
  .row > .btn { flex: 1 1 180px; }

  /* ---------- subject ---------- */
  .subject {
    display: grid; grid-template-columns: auto 1fr; gap: 14px; align-items: center;
    padding: 14px; border: 1px solid var(--line); border-radius: 10px; background: var(--panel-2); margin-bottom: 16px;
  }
  .avatar {
    width: 44px; height: 44px; border-radius: 10px; display: grid; place-items: center;
    background: rgba(255,138,61,.14); color: var(--accent); font-weight: 700; font-family: var(--mono); font-size: 13px;
  }
  select { width: 100%; background: var(--panel-2); border: 1px solid var(--line-2); border-radius: 8px; padding: 11px 12px; font-size: 15px; color: var(--ink); }
  select:focus { outline: none; border-color: var(--accent); }
  .subject .name { font-weight: 600; }
  .subject .meta { color: var(--muted); font-size: 12.5px; }
  .subject .meta .mono { color: var(--ink-2); }

  /* ---------- steps ---------- */
  .steps { list-style: none; margin: 16px 0 0; padding: 0; display: grid; gap: 8px; }
  .step {
    display: grid; grid-template-columns: 30px 1fr auto; gap: 12px; align-items: center;
    padding: 12px 12px 12px 14px; border: 1px solid var(--line); border-radius: 10px; background: var(--panel-2);
    transition: border-color .2s, background .2s;
  }
  .step .n {
    width: 28px; height: 28px; border-radius: 50%; display: grid; place-items: center;
    border: 1px solid var(--line-2); font-family: var(--mono); font-size: 12.5px; color: var(--ink-2);
  }
  .step .t { font-weight: 600; font-size: 14.5px; }
  .step .d { color: var(--muted); font-size: 12.5px; }
  .tag {
    display: inline-block; font-size: 10.5px; font-weight: 700; letter-spacing: .5px; text-transform: uppercase;
    padding: 1px 7px; border-radius: 4px; margin-left: 6px; vertical-align: 1px;
    background: rgba(95,180,255,.12); color: var(--info);
  }
  .tag.exfil { background: rgba(255,93,91,.13); color: var(--bad); }
  .tag.collect { background: rgba(255,194,61,.13); color: var(--warn); }
  .step.running { border-color: var(--accent); background: rgba(255,138,61,.06); }
  .step.running .n { border-color: var(--accent); color: var(--accent); }
  .step.done { border-color: rgba(47,216,150,.4); }
  .step.done .n { background: var(--good); border-color: var(--good); color: #04140d; font-weight: 700; }
  .step.next .n { border-color: var(--ink-2); color: var(--ink); }
  .hint { color: var(--muted); font-size: 12.5px; margin: 12px 0 0; }
  .divider { height: 1px; background: var(--line); margin: 18px 0; }

  /* ---------- engine response ---------- */
  .state { display: flex; align-items: center; gap: 10px; font-size: 13.5px; color: var(--ink-2); }
  .spinner {
    width: 14px; height: 14px; border-radius: 50%; border: 2px solid var(--line-2); border-top-color: var(--accent);
    animation: spin .8s linear infinite;
  }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .spinner { animation: none; } * { transition: none !important; } }

  .empty { text-align: center; padding: 38px 12px; color: var(--muted); }
  .empty b { display: block; color: var(--ink-2); font-size: 15px; margin-bottom: 4px; }

  .score { display: grid; grid-template-columns: auto 1fr; gap: 22px; align-items: center; }
  .risk-num { font-family: var(--mono); font-size: 64px; line-height: 1; font-weight: 700; letter-spacing: -2px; }
  .risk-num small { font-size: 18px; color: var(--muted); letter-spacing: 0; font-weight: 500; }
  .risk-label { color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: .6px; margin-bottom: 6px; }
  .lane {
    display: inline-block; font-weight: 700; font-size: 12px; letter-spacing: .6px; padding: 4px 10px; border-radius: 6px;
    background: var(--raised); color: var(--ink-2);
  }
  .lane.AUTO_FLAG { background: rgba(255,93,91,.16); color: var(--bad); }
  .lane.ANALYST_REVIEW { background: rgba(255,194,61,.16); color: var(--warn); }
  .lane.MONITOR { background: rgba(95,180,255,.14); color: var(--info); }
  .meter { height: 8px; border-radius: 99px; background: var(--raised); overflow: hidden; margin: 12px 0 10px; }
  .meter i { display: block; height: 100%; width: 0; border-radius: 99px; background: var(--ink-2); transition: width .6s ease, background .3s; }
  .kv { display: grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap: 10px; margin-top: 4px; }
  .kv div { background: var(--panel-2); border: 1px solid var(--line); border-radius: 8px; padding: 9px 11px; }
  .kv span { display: block; color: var(--muted); font-size: 11.5px; }
  .kv b { font-family: var(--mono); font-size: 16px; }

  .sub-h { font-size: 11.5px; letter-spacing: .6px; text-transform: uppercase; color: var(--muted); margin: 20px 0 8px; font-weight: 600; }
  .chain { display: grid; grid-template-columns: repeat(6, minmax(0,1fr)); gap: 4px; }
  .chain div {
    text-align: center; font-size: 10.5px; font-weight: 600; letter-spacing: .4px; text-transform: uppercase;
    padding: 8px 2px; border-radius: 6px; background: var(--panel-2); border: 1px solid var(--line); color: var(--muted);
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .chain div.on { background: rgba(255,93,91,.14); border-color: rgba(255,93,91,.5); color: #ffb3b2; }

  .climb { display: flex; align-items: flex-end; gap: 8px; height: 92px; padding: 8px 10px 0; background: var(--panel-2); border: 1px solid var(--line); border-radius: 8px; }
  .climb .bar { flex: 1 1 0; max-width: 56px; display: flex; flex-direction: column; align-items: center; justify-content: flex-end; height: 100%; gap: 3px; }
  .climb .bar i { display: block; width: 100%; border-radius: 4px 4px 0 0; background: var(--ink-2); min-height: 2px; transition: height .5s ease; }
  .climb .bar span { font-family: var(--mono); font-size: 11px; color: var(--ink-2); }
  .climb-x { display: flex; gap: 8px; padding: 4px 10px 0; }
  .climb-x span { flex: 1 1 0; max-width: 56px; text-align: center; font-size: 10.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

  .mit { display: grid; grid-template-columns: auto 1fr; gap: 6px 14px; font-size: 13px; padding: 12px 14px; border-radius: 8px; border: 1px solid var(--line); background: var(--panel-2); }
  .mit dt { color: var(--muted); }
  .mit dd { margin: 0; font-family: var(--mono); color: var(--ink); overflow-wrap: anywhere; }
  .ok-t { color: var(--good) !important; } .bad-t { color: var(--bad) !important; }

  .open { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-top: 18px; }
  .open .mono { font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }
  a.btn { text-decoration: none; }

  .log {
    font-family: var(--mono); font-size: 12px; line-height: 1.65; background: #05080a; border: 1px solid var(--line);
    border-radius: 8px; padding: 10px 12px; height: 168px; overflow-y: auto; color: var(--ink-2);
  }
  .log .ts { color: var(--muted); }
  .log .e { color: var(--bad); } .log .g { color: var(--good); } .log .a { color: var(--accent); }

  .err-box { margin-top: 12px; padding: 10px 12px; border-radius: 8px; background: rgba(255,93,91,.08); border: 1px solid rgba(255,93,91,.35); color: #ffb3b2; font-size: 13px; }
</style>
</head>
<body>

<header>
  <div class="brand">
    <svg width="26" height="26" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M12 2.5 4 5.5v6.2c0 4.6 3.3 8.6 8 9.8 4.7-1.2 8-5.2 8-9.8V5.5l-8-3Z" stroke="#ff8a3d" stroke-width="1.8" stroke-linejoin="round"/>
      <path d="M8 12.5h2.2l1.3-3 2 6 1.3-3H16" stroke="#ff8a3d" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>
    <div><b>SentinelTrace</b> <span>&nbsp;Live Attack Console</span></div>
  </div>
  <span class="pill" id="engine-pill"><span class="dot" id="engine-dot"></span><span id="engine-text">Checking engine&hellip;</span></span>
  <span class="pill hidden" id="user-pill"><span id="user-text"></span></span>
  <button class="linkbtn hidden" id="logout-btn" type="button">Sign out</button>
</header>

<!-- ============ SIGN IN ============ -->
<section id="signin-view" class="signin hidden">
  <div class="panel"><div class="panel-b" style="padding:26px;">
    <h1>Operator sign-in</h1>
    <p>You play the insider. Every action you send is written as real log data and scored live by the detection engine.</p>
    <form id="login-form" autocomplete="on">
      <label for="u">Username</label>
      <input id="u" name="username" autocomplete="username" required>
      <label for="p">Password</label>
      <input id="p" name="password" type="password" autocomplete="current-password" required>
      <button class="btn btn-primary btn-block" id="login-btn" type="submit" style="margin-top:20px;">Sign in</button>
      <div class="err-box hidden" id="login-err" role="alert"></div>
    </form>
  </div></div>
</section>

<!-- ============ CONSOLE ============ -->
<div id="console-view" class="hidden">
  <p class="notice"><b>Controlled simulation.</b> Events are written to a dedicated synthetic dataset and scored by the same engine that scores every other incident. Nothing leaves this network.</p>
  <main>
    <div class="grid">

      <!-- left: playbook -->
      <section class="panel">
        <div class="panel-h"><h2>Insider playbook</h2><span class="pill mono" id="day-pill" title="Time of the latest injected event">ready</span></div>
        <div class="panel-b">
          <label for="user-pick" style="margin-top:0;">Who plays the insider?</label>
          <select id="user-pick" aria-label="Employee"></select>
          <div class="subject" style="margin-top:12px;">
            <div class="avatar" id="subj-av">--</div>
            <div>
              <div class="name"><span id="subj-name">&ndash;</span> <span class="tag" id="subj-role"></span></div>
              <div class="meta">Own workstation <span class="mono" id="subj-own">&ndash;</span> &middot; colleague's workstation <span class="mono" id="subj-for">&ndash;</span> &middot; 9-week clean baseline</div>
            </div>
          </div>

          <div class="sub-h" style="margin-top:4px;">Attack severity</div>
          <div class="row">
            <button class="btn btn-outline" id="low-btn" type="button">Low attack<br><small style="font-weight:400;color:var(--muted)">off-hours logon + USB</small></button>
            <button class="btn btn-primary" id="high-btn" type="button">High attack<br><small style="font-weight:400">full kill chain</small></button>
          </div>
          <div class="divider"></div>
          <div class="sub-h" style="margin-top:0;">Or build it step by step</div>

          <div class="row">
            <button class="btn btn-outline" id="autoplay-btn" type="button">&#9654;&nbsp; Play steps one by one</button>
          </div>
          <button class="btn btn-outline btn-block hidden" id="stop-btn" type="button" style="margin-top:10px;">Stop after this step</button>

          <ol class="steps" id="steps"></ol>
          <p class="hint">Every event is stamped with the current time. Steps add to the attack in progress, so the risk climbs with each one. Reset before each new demo.</p>

          <div class="divider"></div>
          <button class="btn btn-danger btn-block" id="reset-btn" type="button">Reset demo (all employees)</button>
        </div>
      </section>

      <!-- right: engine response -->
      <section class="panel">
        <div class="panel-h"><h2>Detection engine response</h2><div class="state" id="state"><span>Idle</span></div></div>
        <div class="panel-b">
          <div id="result-empty" class="empty">
            <b>No activity yet</b>
            Send a step or run the attack. The engine's verdict appears here, and on the analyst dashboard, within seconds.
          </div>

          <div id="result" class="hidden">
            <div class="score">
              <div>
                <div class="risk-label">Risk</div>
                <div class="risk-num" id="r-risk">0<small>/100</small></div>
              </div>
              <div>
                <span class="lane" id="r-lane">&ndash;</span>
                <div class="meter"><i id="r-meter"></i></div>
                <div class="kv">
                  <div><span>Confidence</span><b id="r-conf">&ndash;</b></div>
                  <div><span>Signals</span><b id="r-sig">&ndash;</b></div>
                  <div><span>Events</span><b id="r-evt">&ndash;</b></div>
                </div>
              </div>
            </div>

            <div class="sub-h">Kill chain reached</div>
            <div class="chain" id="r-chain"></div>

            <div class="sub-h">Risk as evidence arrived</div>
            <div class="climb" id="r-climb"></div>
            <div class="climb-x" id="r-climb-x"></div>

            <div id="r-mit-wrap" class="hidden">
              <div class="sub-h">Automated response</div>
              <dl class="mit" id="r-mit"></dl>
            </div>

            <div class="open">
              <span class="mono" id="r-id"></span>
              <a class="btn btn-outline btn-sm" id="r-open" target="_blank" rel="noopener">Open in analyst dashboard &rarr;</a>
            </div>
          </div>

          <div class="err-box hidden" id="act-err" role="alert"></div>

          <div class="sub-h">Activity</div>
          <div class="log" id="log" aria-live="polite"></div>
        </div>
      </section>

    </div>
  </main>
</div>

<script>
(function () {
  "use strict";
  var API = "/api/v1";
  var params = new URLSearchParams(location.search);
  var DASHBOARD = params.get("dashboard") || (location.protocol + "//" + location.hostname + ":5173");
  var STEP_DELAY_MS = 2500;

  var STEPS = [
    { id: "offhours_logon",      title: "Off-hours logon",           tag: "Access",       cls: "",        detail: "Logs on to own PC-1000 well outside the working window learned from 9 weeks of history." },
    { id: "usb_connect_foreign", title: "USB drive on a colleague's PC", tag: "Staging",  cls: "",        detail: "Plugs removable media into PC-1009, a machine this employee never uses." },
    { id: "file_copy_burst",     title: "Copy 45 files to USB",      tag: "Collection",   cls: "collect", detail: "Burst of 45 spreadsheets, PDFs and archives copied in about 6 minutes." },
    { id: "usb_disconnect",      title: "Unplug the USB drive",      tag: "Staging",      cls: "",        detail: "Removes the drive once the copy finishes." },
    { id: "leak_upload",         title: "Upload to a paste site",    tag: "Exfiltration", cls: "exfil",   detail: "Three uploads to pastebin.com: financials, contracts, roadmap." }
  ];
  var STAGES = ["Context", "Recon", "Staging", "Collection", "Exfil", "Evasion"];

  var $ = function (id) { return document.getElementById(id); };
  var busy = false, stopRequested = false;
  var roster = [], currentUser = null;
  var chainActive = false;      // has the current attack been opened (step 1 or later)?
  var history = [];             // [{label, risk}] for the current attack
  var doneSteps = {};

  /* ---------- helpers ---------- */
  function now() { var d = new Date(); return d.toTimeString().slice(0, 8); }
  function log(msg, kind) {
    var line = document.createElement("div");
    var ts = document.createElement("span"); ts.className = "ts"; ts.textContent = now() + "  ";
    var body = document.createElement("span"); if (kind) body.className = kind; body.textContent = msg;
    line.appendChild(ts); line.appendChild(body);
    var box = $("log"); box.appendChild(line); box.scrollTop = box.scrollHeight;
  }
  function show(el, on) { el.classList.toggle("hidden", !on); }
  function laneColor(lane) {
    return lane === "AUTO_FLAG" ? "var(--bad)" : lane === "ANALYST_REVIEW" ? "var(--warn)" : lane === "MONITOR" ? "var(--info)" : "var(--ink-2)";
  }
  function errText(data, status) {
    if (data && (data.detail || data.title)) {
      return typeof data.detail === "string" ? data.detail : (data.title || JSON.stringify(data.detail));
    }
    return status === 0 ? "cannot reach the server" : "HTTP " + status;
  }
  function call(method, path, body) {
    return fetch(API + path, {
      method: method, credentials: "include",
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body)
    }).then(function (r) {
      return r.text().then(function (t) {
        var data = null; try { data = t ? JSON.parse(t) : null; } catch (e) {}
        if (!r.ok) { var err = new Error(errText(data, r.status)); err.status = r.status; throw err; }
        return data;
      });
    }, function () { var err = new Error("cannot reach the server"); err.status = 0; throw err; });
  }
  function sleep(ms) { return new Promise(function (res) { setTimeout(res, ms); }); }

  /* ---------- engine health ---------- */
  function checkHealth() {
    call("GET", "/health").then(function (h) {
      $("engine-dot").className = "dot ok";
      $("engine-text").textContent = "Engine online · " + h.engine.rules_loaded + " rules · " + location.host;
    }, function () {
      $("engine-dot").className = "dot bad";
      $("engine-text").textContent = "Engine unreachable · " + location.host;
    });
  }

  /* ---------- views ---------- */
  function showSignin() {
    show($("signin-view"), true); show($("console-view"), false);
    show($("user-pill"), false); show($("logout-btn"), false);
    setTimeout(function () { $("u").focus(); }, 0);
  }
  function showConsole(account) {
    $("user-text").textContent = account.display_name + " · " + account.role.replace(/_/g, " ");
    show($("signin-view"), false); show($("console-view"), true);
    show($("user-pill"), true); show($("logout-btn"), true);
  }

  /* ---------- steps list ---------- */
  function renderSteps(runningId) {
    var ol = $("steps"); ol.innerHTML = "";
    var nextIdx = -1;
    for (var k = 0; k < STEPS.length; k++) { if (!doneSteps[STEPS[k].id]) { nextIdx = k; break; } }
    STEPS.forEach(function (s, i) {
      var li = document.createElement("li");
      li.className = "step" + (doneSteps[s.id] ? " done" : "") + (runningId === s.id ? " running" : "") +
                     (!runningId && i === nextIdx && chainActive ? " next" : "");
      li.innerHTML =
        '<div class="n">' + (doneSteps[s.id] ? "&#10003;" : (i + 1)) + '</div>' +
        '<div><div class="t"></div><div class="d"></div></div>' +
        '<button class="btn btn-outline btn-sm" type="button">Send</button>';
      li.querySelector(".t").textContent = s.title;
      var tag = document.createElement("span"); tag.className = "tag " + s.cls; tag.textContent = s.tag;
      li.querySelector(".t").appendChild(tag);
      li.querySelector(".d").textContent = s.detail;
      var b = li.querySelector("button");
      b.disabled = busy;
      if (runningId === s.id) b.textContent = "Sending…";
      else if (doneSteps[s.id]) b.textContent = "Send again";
      b.addEventListener("click", function () { runSteps([i]); });
      ol.appendChild(li);
    });
  }

  function setBusy(on, label) {
    busy = on;
    ["autoplay-btn", "low-btn", "high-btn", "reset-btn", "user-pick"].forEach(function (id) { $(id).disabled = on; });
    var st = $("state");
    if (on) {
      st.innerHTML = '<span class="spinner"></span><span></span>';
      st.lastChild.textContent = label || "Scoring…";
    } else {
      st.innerHTML = "<span>Idle</span>";
    }
  }

  var timer = null;
  function startTimer(label) {
    var t0 = Date.now();
    setBusy(true, label + " · 0.0s");
    timer = setInterval(function () {
      var s = ((Date.now() - t0) / 1000).toFixed(1);
      var el = $("state").lastChild; if (el) el.textContent = label + " · " + s + "s";
    }, 100);
    return t0;
  }
  function stopTimer() { clearInterval(timer); timer = null; }

  /* ---------- result rendering ---------- */
  function pickIncident(data) {
    var list = (data && data.incidents_today) || [];
    if (!list.length) return null;
    return list.slice().sort(function (a, b) { return b.risk - a.risk; })[0];
  }

  function renderResult(data, label) {
    var inc = pickIncident(data);
    $("day-pill").textContent = data.injected_through.slice(0, 16).replace("T", " ");
    show($("result-empty"), false); show($("result"), true);
    history.push({ label: label, risk: inc ? inc.risk : 0 });

    var risk = inc ? inc.risk : 0;
    $("r-risk").innerHTML = "";
    $("r-risk").appendChild(document.createTextNode(risk.toFixed(1)));
    var sm = document.createElement("small"); sm.textContent = "/100"; $("r-risk").appendChild(sm);
    var lane = inc ? inc.triage_lane : "NO_INCIDENT";
    $("r-lane").className = "lane " + lane;
    $("r-lane").textContent = inc ? lane.replace(/_/g, " ") : "NO INCIDENT YET";
    $("r-meter").style.width = Math.max(0, Math.min(100, risk)) + "%";
    $("r-meter").style.background = laneColor(lane);
    $("r-risk").style.color = laneColor(lane);
    $("r-conf").textContent = inc ? inc.confidence.toFixed(2) : "–";
    $("r-sig").textContent = inc ? inc.signal_count : "0";
    $("r-evt").textContent = inc ? inc.event_count : "0";

    var chain = $("r-chain"); chain.innerHTML = "";
    STAGES.forEach(function (name, i) {
      var d = document.createElement("div"); d.textContent = name;
      if (inc && inc.stages.indexOf(i) !== -1) d.className = "on";
      chain.appendChild(d);
    });

    var climb = $("r-climb"), cx = $("r-climb-x"); climb.innerHTML = ""; cx.innerHTML = "";
    history.forEach(function (h) {
      var bar = document.createElement("div"); bar.className = "bar";
      var v = document.createElement("span"); v.textContent = Math.round(h.risk);
      var fill = document.createElement("i");
      fill.style.height = Math.max(2, h.risk * 0.62) + "px";
      fill.style.background = h.risk >= 60 ? "var(--bad)" : h.risk >= 35 ? "var(--warn)" : "var(--info)";
      bar.appendChild(v); bar.appendChild(fill); climb.appendChild(bar);
      var lab = document.createElement("span"); lab.textContent = h.label; lab.title = h.label; cx.appendChild(lab);
    });

    var m = inc && inc.mitigation;
    show($("r-mit-wrap"), !!m);
    if (m) {
      var rows = [
        ["Action", m.status === "SUCCESS" ? "Isolation request sent" : "Isolation request " + String(m.status).toLowerCase(), m.status === "SUCCESS" ? "ok-t" : "bad-t"],
        ["Endpoint", m.isolation_status.replace(/_/g, " ").toLowerCase(), m.isolation_status === "SIMULATED_ISOLATED" ? "ok-t" : ""],
        ["Target", [m.target_type, m.target_value].filter(Boolean).join(" ") || "–", ""],
        ["Threat weight", m.threat_weight + " (threshold " + m.threshold + ")", ""]
      ];
      var dl = $("r-mit"); dl.innerHTML = "";
      rows.forEach(function (r) {
        var dt = document.createElement("dt"); dt.textContent = r[0];
        var dd = document.createElement("dd"); dd.textContent = r[1]; if (r[2]) dd.className = r[2];
        dl.appendChild(dt); dl.appendChild(dd);
      });
    }

    if (inc) {
      $("r-id").textContent = inc.incident_id;
      $("r-open").href = DASHBOARD + "/incidents/" + encodeURIComponent(inc.incident_id);
      show($("r-open"), true);
    } else {
      $("r-id").textContent = "Signals recorded; not yet enough correlated evidence for an incident.";
      show($("r-open"), false);
    }
    return inc;
  }

  function resetResultView() {
    history = []; doneSteps = {}; chainActive = false;
    show($("result"), false); show($("result-empty"), true);
    $("day-pill").textContent = "ready";
  }

  /* ---------- actions ---------- */
  function handleErr(e) {
    if (e.status === 401) { log("Session expired. Sign in again.", "e"); showSignin(); return; }
    $("act-err").textContent = "Request failed: " + e.message;
    show($("act-err"), true);
    log("Failed: " + e.message, "e");
  }

  function inject(payload, label, stepId) {
    show($("act-err"), false);
    payload.user_id = currentUser.user_id;
    renderSteps(stepId);
    var t0 = startTimer(stepId ? "Sending “" + label + "”" : "Running " + label.toLowerCase());
    log("Sent: " + label + " as " + currentUser.user_id + " → engine rescoring", "a");
    return call("POST", "/live-demo/inject", payload).then(function (data) {
      stopTimer();
      var secs = ((Date.now() - t0) / 1000).toFixed(1);
      var inc = renderResult(data, label);
      if (inc) log("Scored in " + secs + "s: risk " + inc.risk.toFixed(1) + ", confidence " + inc.confidence.toFixed(2) + ", " + inc.triage_lane.replace(/_/g, " "), inc.triage_lane === "AUTO_FLAG" ? "e" : "g");
      else log("Scored in " + secs + "s: no incident yet", "g");
      if (inc && inc.mitigation && inc.mitigation.status === "SUCCESS") log("Automated response: " + [inc.mitigation.target_type, inc.mitigation.target_value].filter(Boolean).join(" ") + " isolated (simulated)", "e");
      return data;
    }, function (e) { stopTimer(); throw e; });
  }

  function runSteps(indices) {
    if (busy || !currentUser) return Promise.resolve();
    stopRequested = false;
    var auto = indices.length > 1;
    if (auto) { resetResultView(); show($("stop-btn"), true); }
    var p = Promise.resolve();
    indices.forEach(function (idx, n) {
      p = p.then(function () {
        if (stopRequested) return;
        var s = STEPS[idx];
        // Step 1 always opens a fresh attack (a new simulated day); every
        // other step joins the attack in progress, if there is one.
        var cont = idx !== 0 && chainActive;
        if (idx === 0 && !auto) { history = []; doneSteps = {}; }
        return inject({ actions: [s.id], continue_attack: cont }, s.title, s.id).then(function () {
          chainActive = true; doneSteps[s.id] = true;
          renderSteps(null); setBusy(false);
          if (auto && n < indices.length - 1 && !stopRequested) {
            setBusy(true, "Next step in " + (STEP_DELAY_MS / 1000) + "s");
            return sleep(STEP_DELAY_MS);
          }
        });
      });
    });
    return p.catch(handleErr).then(function () {
      if (auto && stopRequested) log("Stopped by operator.", "a");
      stopRequested = false; show($("stop-btn"), false); setBusy(false); renderSteps(null);
    });
  }

  $("autoplay-btn").addEventListener("click", function () { runSteps([0, 1, 2, 3, 4]); });
  $("stop-btn").addEventListener("click", function () { stopRequested = true; $("stop-btn").disabled = true; $("stop-btn").textContent = "Stopping after this step…"; });

  function runSeverity(sev, label, doneIds) {
    if (busy || !currentUser) return;
    resetResultView();
    inject({ severity: sev }, label, null).then(function () {
      doneIds.forEach(function (id) { doneSteps[id] = true; });
      chainActive = sev === "low";   // a low attack can be escalated step by step
    }).catch(handleErr).then(function () { setBusy(false); renderSteps(null); });
  }
  $("low-btn").addEventListener("click", function () { runSeverity("low", "Low attack", ["offhours_logon", "usb_connect_foreign"]); });
  $("high-btn").addEventListener("click", function () { runSeverity("high", "High attack", STEPS.map(function (x) { return x.id; })); });

  $("reset-btn").addEventListener("click", function () {
    if (busy) return;
    show($("act-err"), false);
    setBusy(true, "Restoring clean baseline…");
    call("POST", "/live-demo/reset").then(function () {
      resetResultView();
      log("Reset: every injected event and live incident removed. Clean baseline restored.", "g");
    }).catch(handleErr).then(function () { setBusy(false); renderSteps(null); });
  });

  /* ---------- auth ---------- */
  $("login-form").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var u = $("u").value.trim(), pw = $("p").value;
    if (!u || !pw) return;
    var btn = $("login-btn"); btn.disabled = true; btn.textContent = "Signing in…";
    show($("login-err"), false);
    call("POST", "/auth/login", { username: u, password: pw }).then(function (data) {
      $("p").value = "";
      showConsole(data.account);
      loadRoster();
      log("Signed in as " + data.account.username + ".", "g");
    }, function (e) {
      $("login-err").textContent = e.status === 401 ? "Wrong username or password." : "Sign-in failed: " + e.message;
      show($("login-err"), true);
    }).then(function () { btn.disabled = false; btn.textContent = "Sign in"; });
  });

  $("logout-btn").addEventListener("click", function () {
    call("POST", "/auth/logout").catch(function () {}).then(function () { resetResultView(); showSignin(); });
  });

  /* ---------- employee picker ---------- */
  function selectUser(id, quiet) {
    currentUser = roster.filter(function (r) { return r.user_id === id; })[0] || roster[0];
    var i = roster.indexOf(currentUser);
    $("user-pick").value = currentUser.user_id;
    $("subj-av").textContent = currentUser.user_id.slice(0, 2);
    $("subj-name").textContent = currentUser.name.replace(/^User /, "Employee ") + " (" + currentUser.user_id + ")";
    $("subj-role").textContent = currentUser.role + " \u00b7 " + currentUser.department;
    $("subj-own").textContent = currentUser.own_pc;
    $("subj-for").textContent = roster[(i + 9) % roster.length].own_pc;
    resetResultView(); renderSteps(null);
    if (!quiet) log("Switched to " + currentUser.user_id + ".", "a");
  }
  $("user-pick").addEventListener("change", function () { selectUser($("user-pick").value); });
  function loadRoster() {
    call("GET", "/live-demo/users").then(function (d) {
      roster = d.users;
      var sel = $("user-pick"); sel.innerHTML = "";
      roster.forEach(function (r) {
        var o = document.createElement("option"); o.value = r.user_id;
        o.textContent = r.user_id + " \u00b7 " + r.role + ", " + r.department;
        sel.appendChild(o);
      });
      selectUser(d["default"], true);
    }, function (e) { if (e.status === 401) showSignin(); else log("Could not load employees: " + e.message, "e"); });
  }

  /* ---------- boot ---------- */
  renderSteps(null);
  checkHealth();
  setInterval(checkHealth, 15000);
  call("GET", "/auth/me").then(function (acc) {
    showConsole(acc);
    loadRoster();
    log("Session restored for " + acc.username + ".", "g");
  }, function () { showSignin(); });
})();
</script>
</body>
</html>
"""
