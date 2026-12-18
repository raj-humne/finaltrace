"""A self-contained, zero-install control panel for the two-laptop live demo
(docs/10-LIVE-DEMO.md). Served as one static HTML page with inline JS -
whoever's playing "the insider" opens a URL in any browser, on any device,
logs in on the page itself, and clicks buttons. No Python, no pip install,
no terminal on their machine at all - tools/live_demo_inject.py remains the
scriptable alternative for a rehearsed, timed run; this is the walk-up-and-
click alternative for someone who isn't comfortable with a terminal.

Every button calls the exact same real endpoints
(POST /auth/login, GET /live-demo/users, POST /live-demo/inject,
POST /live-demo/reset) that the CLI script and any other client use - this
page contains no detection logic of its own, only fetch() calls with
credentials: 'include' so the session cookie set by /auth/login is sent on
every follow-up request.

Design: one memorable element, the threat scale - a 0-100 bar split at the
engine's real triage boundaries (config/triage.yaml: risk 40 and 70) with a
fill that moves as each step lands. Everything else is quiet: sections divided
by rules, not cards. Light by default, dark with the device's dark mode.

No external fonts, scripts or images: venue Wi-Fi is often offline or
filtered, and the page must render the same with no internet at all.
"""
from __future__ import annotations

CONSOLE_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>SentinelTrace &middot; Attack console</title>
<style>
  :root {
    --bg: #e9edf1; --surface: #ffffff; --sunken: #f3f6f8;
    --ink: #0f1b27; --ink-2: #3b4a59; --muted: #66768a;
    --line: #d3dbe3; --line-2: #b5c0cc;
    --brand: #12385f; --brand-ink: #ffffff; --brand-hover: #1b4d82;
    --calm: #1f7f8e; --caution: #c98a0d; --alarm: #c33a2f; --done: #1f8a5f;
    --calm-bg: #e3f1f3; --caution-bg: #fbf0d6; --alarm-bg: #f9e1de;
    --focus: #1b6fd1;
    --sans: "Bahnschrift", "Segoe UI Variable Text", "Segoe UI", system-ui, -apple-system, Roboto, sans-serif;
    --mono: ui-monospace, "Cascadia Mono", "SF Mono", Consolas, Menlo, monospace;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #0b121a; --surface: #121c27; --sunken: #0e1620;
      --ink: #e8eef5; --ink-2: #b4c1ce; --muted: #8190a0;
      --line: #223040; --line-2: #34475a;
      --brand: #6aa9f0; --brand-ink: #08121d; --brand-hover: #8bbdf5;
      --calm: #46b3c4; --caution: #e2a93a; --alarm: #ec6a5f; --done: #3ec58d;
      --calm-bg: #12303a; --caution-bg: #35290f; --alarm-bg: #3a1815;
      --focus: #7db6ff;
    }
  }
  * { box-sizing: border-box; }
  html { color-scheme: light dark; }
  body {
    margin: 0; background: var(--bg); color: var(--ink);
    font: 15px/1.5 var(--sans); -webkit-font-smoothing: antialiased; min-height: 100vh;
  }
  button, input, select { font: inherit; color: inherit; }
  :focus-visible { outline: 3px solid var(--focus); outline-offset: 2px; border-radius: 6px; }
  .hidden { display: none !important; }
  .num { font-variant-numeric: tabular-nums; }
  .mono { font-family: var(--mono); }

  /* ---------- header ---------- */
  header {
    display: flex; align-items: center; gap: 18px; flex-wrap: wrap;
    padding: 12px 28px; background: var(--surface); border-bottom: 1px solid var(--line);
  }
  .brand { display: flex; align-items: center; gap: 10px; margin-right: auto; }
  .brand b { font-size: 17px; font-weight: 700; letter-spacing: .1px; }
  .brand span { color: var(--muted); }
  .status { display: inline-flex; align-items: center; gap: 8px; font-size: 13.5px; color: var(--ink-2); }
  .dot { width: 9px; height: 9px; border-radius: 50%; background: var(--line-2); flex: none; }
  .dot.ok { background: var(--done); }
  .dot.bad { background: var(--alarm); }
  .who { font-size: 13.5px; color: var(--ink-2); }
  .link { background: none; border: 0; padding: 4px 2px; color: var(--muted); cursor: pointer; font-size: 13.5px; text-decoration: underline; text-underline-offset: 3px; }
  .link:hover { color: var(--ink); }

  /* ---------- layout ---------- */
  main { max-width: 1280px; margin: 0 auto; padding: 26px 28px 56px; }
  .cols { display: grid; grid-template-columns: minmax(340px, 420px) minmax(0, 1fr); gap: 36px; align-items: start; }
  @media (max-width: 960px) { .cols { grid-template-columns: 1fr; gap: 28px; } header, main { padding-left: 16px; padding-right: 16px; } }
  .rail { background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 6px 22px 22px; }
  .rail section { padding: 20px 0; border-top: 1px solid var(--line); }
  .rail section:first-child { border-top: 0; }
  h2 { margin: 0 0 12px; font-size: 15px; font-weight: 700; }
  .help { margin: 0 0 12px; color: var(--muted); font-size: 13.5px; }

  /* ---------- controls ---------- */
  label { display: block; margin: 0 0 6px; font-size: 13.5px; color: var(--ink-2); }
  input, select {
    width: 100%; padding: 11px 12px; background: var(--sunken); border: 1px solid var(--line-2);
    border-radius: 9px; font-size: 15px;
  }
  .btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 8px; cursor: pointer;
    padding: 11px 16px; border-radius: 9px; border: 1px solid transparent; font-weight: 650; font-size: 14.5px;
    transition: background-color .15s, border-color .15s;
  }
  .btn:disabled { opacity: .45; cursor: not-allowed; }
  .btn-brand { background: var(--brand); color: var(--brand-ink); }
  .btn-brand:hover:not(:disabled) { background: var(--brand-hover); }
  .btn-line { background: transparent; border-color: var(--line-2); color: var(--ink); }
  .btn-line:hover:not(:disabled) { border-color: var(--ink-2); }
  .btn-danger { background: transparent; color: var(--alarm); border-color: color-mix(in srgb, var(--alarm) 45%, transparent); }
  .btn-danger:hover:not(:disabled) { background: var(--alarm-bg); }
  .btn-block { width: 100%; }
  .btn-sm { padding: 6px 12px; font-size: 13px; }

  /* ---------- insider ---------- */
  .persona { margin-top: 14px; }
  .persona .name { font-weight: 700; font-size: 16px; }
  .persona .role { color: var(--muted); font-size: 13.5px; }
  .route { margin-top: 12px; display: flex; align-items: center; gap: 0; font-size: 13px; }
  .pc { padding: 7px 11px; border: 1px solid var(--line-2); border-radius: 8px; background: var(--sunken); white-space: nowrap; }
  .pc small { display: block; color: var(--muted); font-size: 11.5px; line-height: 1.2; }
  .pc b { font-weight: 650; }
  .pc.target { border-color: var(--caution); background: var(--caution-bg); }
  .wire { flex: 1 1 24px; min-width: 24px; height: 2px; background: var(--line-2); position: relative; }
  .wire::after { content: ""; position: absolute; right: -1px; top: -4px; border-left: 7px solid var(--line-2); border-top: 5px solid transparent; border-bottom: 5px solid transparent; }
  .route-note { margin: 8px 0 0; color: var(--muted); font-size: 12.5px; }

  /* ---------- launch ---------- */
  .launch { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .launch button {
    text-align: left; display: block; cursor: pointer; padding: 14px; border-radius: 11px;
    border: 1px solid var(--line-2); background: var(--sunken); transition: border-color .15s, background-color .15s;
  }
  .launch button:hover:not(:disabled) { border-color: var(--ink-2); }
  .launch button:disabled { opacity: .45; cursor: not-allowed; }
  .launch b { display: block; font-size: 16px; }
  .launch span { display: block; margin-top: 4px; font-size: 12.8px; color: var(--muted); line-height: 1.4; }
  .launch .lo b { color: var(--calm); }
  .launch .hi b { color: var(--alarm); }
  .launch .hi { background: var(--alarm-bg); border-color: color-mix(in srgb, var(--alarm) 40%, transparent); }
  @media (max-width: 440px) { .launch { grid-template-columns: 1fr; } }

  /* ---------- step timeline ---------- */
  .steps { list-style: none; margin: 0; padding: 0; }
  .step { display: grid; grid-template-columns: 22px 1fr auto; gap: 12px; padding: 0 0 16px; position: relative; align-items: start; }
  .step:last-child { padding-bottom: 0; }
  .step::before { content: ""; position: absolute; left: 10px; top: 22px; bottom: 0; width: 2px; background: var(--line); }
  .step:last-child::before { display: none; }
  .pin { width: 22px; height: 22px; border-radius: 50%; border: 2px solid var(--line-2); background: var(--surface); display: grid; place-items: center; font-size: 12px; color: var(--surface); margin-top: 1px; z-index: 1; }
  .step.running .pin { border-color: var(--caution); background: var(--caution-bg); }
  .step.running .pin::after { content: ""; width: 8px; height: 8px; border-radius: 50%; background: var(--caution); }
  .step.done .pin { border-color: var(--done); background: var(--done); }
  .step.done::before { background: var(--done); }
  .step .t { font-weight: 650; font-size: 14.5px; line-height: 1.3; }
  .step .d { color: var(--muted); font-size: 13px; margin-top: 2px; }
  .step .stage { font-weight: 500; color: var(--muted); font-size: 12.5px; margin-left: 6px; }
  .step-actions { margin-top: 16px; display: flex; gap: 10px; flex-wrap: wrap; }
  .step-actions .btn { flex: 1 1 140px; }

  /* ---------- verdict panel ---------- */
  .stage-panel { min-width: 0; }
  .hero { background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 24px 28px 26px; }
  .hero-top { display: flex; align-items: flex-end; justify-content: space-between; gap: 20px; flex-wrap: wrap; }
  .hero h2 { margin: 0 0 2px; color: var(--ink-2); font-weight: 600; }
  .score { font-size: clamp(60px, 9vw, 104px); line-height: .95; font-weight: 700; letter-spacing: -2px; }
  .score small { font-size: .28em; letter-spacing: 0; color: var(--muted); font-weight: 500; margin-left: 4px; }
  .verdict { text-align: right; }
  .lane { display: inline-block; padding: 5px 13px; border-radius: 999px; font-weight: 700; font-size: 14.5px; background: var(--sunken); color: var(--muted); border: 1px solid var(--line-2); }
  .lane.AUTO_FLAG { background: var(--alarm-bg); color: var(--alarm); border-color: transparent; }
  .lane.ANALYST_REVIEW { background: var(--caution-bg); color: var(--caution); border-color: transparent; }
  .lane.MONITOR, .lane.SUPPRESSED { background: var(--calm-bg); color: var(--calm); border-color: transparent; }
  .clock { margin-top: 8px; color: var(--muted); font-size: 13px; }

  .scale { position: relative; margin: 26px 0 0; padding-bottom: 30px; }
  .track {
    position: relative; height: 18px; border-radius: 9px; overflow: hidden;
    background: linear-gradient(90deg, var(--calm-bg) 0 40%, var(--caution-bg) 40% 70%, var(--alarm-bg) 70% 100%);
    border: 1px solid var(--line);
  }
  .fill { position: absolute; left: 0; top: 0; bottom: 0; width: 0; background: var(--muted); border-radius: 9px 0 0 9px; transition: width .8s cubic-bezier(.2,.8,.2,1), background-color .3s; }
  .tick { position: absolute; top: 0; height: 18px; width: 2px; background: var(--surface); opacity: .9; }
  .zone { position: absolute; top: 24px; font-size: 12.8px; color: var(--muted); white-space: nowrap; }
  .zone b { color: var(--ink-2); font-weight: 650; }
  .zone.z1 { left: 0; } .zone.z2 { left: 40%; padding-left: 8px; } .zone.z3 { left: 70%; padding-left: 8px; }
  @media (max-width: 520px) { .zone span { display: none; } }

  .facts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); margin-top: 6px; border-top: 1px solid var(--line); }
  .fact { padding: 14px 0 0; }
  .fact + .fact { padding-left: 18px; border-left: 1px solid var(--line); }
  .fact span { display: block; color: var(--muted); font-size: 13px; }
  .fact b { font-size: 24px; font-weight: 700; }

  .empty { padding: 34px 0 6px; color: var(--muted); max-width: 46ch; }
  .empty b { display: block; color: var(--ink); font-size: 17px; margin-bottom: 4px; }

  .band { margin-top: 20px; background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 20px 28px; }
  .band h2 { margin-bottom: 14px; }
  .chain { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 4px; }
  .link-stage { text-align: center; font-size: 12.8px; color: var(--muted); }
  .link-stage i { display: block; height: 10px; border-radius: 3px; background: var(--sunken); border: 1px solid var(--line); margin-bottom: 7px; transition: background-color .4s, border-color .4s; }
  .link-stage.on { color: var(--ink); font-weight: 650; }
  .link-stage.on i { background: var(--alarm); border-color: var(--alarm); }

  .two { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr); gap: 20px; }
  @media (max-width: 760px) { .two { grid-template-columns: 1fr; } }
  .climb { display: flex; align-items: flex-end; gap: 6px; height: 100px; }
  .bar { flex: 1 1 0; max-width: 60px; height: 100%; display: flex; flex-direction: column; justify-content: flex-end; align-items: center; gap: 4px; }
  .bar i { display: block; width: 100%; min-height: 3px; border-radius: 4px 4px 0 0; transition: height .6s cubic-bezier(.2,.8,.2,1); }
  .bar span { font-size: 12px; color: var(--ink-2); }
  .climb-x { display: flex; gap: 6px; margin-top: 6px; }
  .climb-x span { flex: 1 1 0; max-width: 60px; text-align: center; font-size: 11.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .kv { margin: 0; display: grid; grid-template-columns: auto 1fr; gap: 8px 16px; font-size: 14px; }
  .kv dt { color: var(--muted); }
  .kv dd { margin: 0; font-weight: 600; overflow-wrap: anywhere; }
  .good { color: var(--done); } .bad { color: var(--alarm); }
  .open { margin-top: 16px; display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
  .open .mono { font-size: 12.5px; color: var(--muted); overflow-wrap: anywhere; }
  a.btn { text-decoration: none; }

  .log {
    height: 170px; overflow-y: auto; font-family: var(--mono); font-size: 12.5px; line-height: 1.7;
    background: var(--sunken); border: 1px solid var(--line); border-radius: 10px; padding: 10px 14px; color: var(--ink-2);
  }
  .log .ts { color: var(--muted); margin-right: 10px; }
  .log .e { color: var(--alarm); } .log .g { color: var(--done); } .log .a { color: var(--caution); }
  .err { margin-top: 12px; padding: 10px 14px; border-radius: 9px; background: var(--alarm-bg); color: var(--alarm); font-size: 13.5px; }

  .busy { display: inline-flex; align-items: center; gap: 9px; color: var(--ink-2); font-size: 13.5px; }
  .spin { width: 14px; height: 14px; border-radius: 50%; border: 2px solid var(--line-2); border-top-color: var(--brand); animation: spin .8s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .spin { animation: none; } * { transition: none !important; } }

  /* ---------- sign in ---------- */
  .signin { max-width: 400px; margin: 11vh auto 0; padding: 0 16px; }
  .signin .box { background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 28px; }
  .signin h1 { margin: 0 0 6px; font-size: 22px; }
  .signin p { margin: 0 0 22px; color: var(--muted); font-size: 14px; }
  .signin .field { margin-bottom: 14px; }
</style>
</head>
<body>

<header>
  <div class="brand">
    <svg width="26" height="26" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M12 2.6 4.2 5.5v6c0 4.5 3.2 8.3 7.8 9.6 4.6-1.300 7.800-5.100 7.800-9.600v-6L12 2.600Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>
      <path d="M8 12.400h2.100l1.400-3.200 2 6.200 1.300-3H16" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>
    <div><b>SentinelTrace</b> <span>Attack console</span></div>
  </div>
  <span class="status" role="status"><span class="dot" id="engine-dot"></span><span id="engine-text">Checking the engine</span></span>
  <span class="who hidden" id="user-text"></span>
  <button class="link hidden" id="logout-btn" type="button">Sign out</button>
</header>

<!-- ============ SIGN IN ============ -->
<section id="signin-view" class="signin hidden">
  <div class="box">
    <h1>Sign in to start</h1>
    <p>You play the insider. Everything you send is written as real log data and scored by the live detection engine.</p>
    <form id="login-form">
      <div class="field"><label for="u">Username</label><input id="u" name="username" autocomplete="username" required></div>
      <div class="field"><label for="p">Password</label><input id="p" name="password" type="password" autocomplete="current-password" required></div>
      <button class="btn btn-brand btn-block" id="login-btn" type="submit">Sign in</button>
      <div class="err hidden" id="login-err" role="alert"></div>
    </form>
  </div>
</section>

<!-- ============ CONSOLE ============ -->
<main id="console-view" class="hidden">
  <div class="cols">

    <!-- left rail: set up and launch -->
    <div class="rail">
      <section>
        <h2>Who is the insider?</h2>
        <label for="user-pick">Employee</label>
        <select id="user-pick"></select>
        <div class="persona">
          <div class="name" id="subj-name">&nbsp;</div>
          <div class="role" id="subj-role">&nbsp;</div>
          <div class="route" aria-label="Where the attack happens">
            <div class="pc"><small>Own PC</small><b id="route-own">&ndash;</b></div>
            <div class="wire"></div>
            <div class="pc target"><small>Colleague's PC</small><b id="route-for">&ndash;</b></div>
          </div>
          <p class="route-note">The logon is on their own PC. The USB and file activity happen on the colleague's PC.</p>
        </div>
      </section>

      <section>
        <h2>Launch an attack</h2>
        <div class="launch">
          <button type="button" class="lo" id="low-btn"><b>Low attack</b><span>Off-hours logon, then a USB drive on a colleague's PC.</span></button>
          <button type="button" class="hi" id="high-btn"><b>High attack</b><span>The full chain: copy 45 files, unplug, upload to a paste site.</span></button>
        </div>
      </section>

      <section>
        <h2>Or build it one step at a time</h2>
        <ol class="steps" id="steps"></ol>
        <div class="step-actions">
          <button class="btn btn-line" id="autoplay-btn" type="button">Play all steps</button>
          <button class="btn btn-line hidden" id="stop-btn" type="button">Stop after this step</button>
        </div>
      </section>

      <section>
        <button class="btn btn-danger btn-block" id="reset-btn" type="button">Reset demo for every employee</button>
        <p class="help" style="margin:10px 0 0;">Removes all injected events and incidents. Do this before each new demo.</p>
      </section>
    </div>

    <!-- right: engine verdict -->
    <div class="stage-panel">
      <div class="hero" aria-live="polite">
        <div class="hero-top">
          <div>
            <h2>Threat score</h2>
            <div class="score num" id="r-risk">0<small>/ 100</small></div>
          </div>
          <div class="verdict">
            <span class="lane" id="r-lane">No incident yet</span>
            <div class="clock" id="state"><span>Waiting for the first event</span></div>
          </div>
        </div>

        <div class="scale">
          <div class="track">
            <div class="fill" id="r-fill"></div>
            <div class="tick" style="left:40%"></div><div class="tick" style="left:70%"></div>
          </div>
          <div class="zone z1"><b>Monitor</b> <span>below 40</span></div>
          <div class="zone z2"><b>Analyst review</b> <span>40 to 70</span></div>
          <div class="zone z3"><b>Auto-flag</b> <span>70 and up</span></div>
        </div>

        <div class="facts num">
          <div class="fact"><span>Confidence</span><b id="r-conf">&ndash;</b></div>
          <div class="fact"><span>Signals</span><b id="r-sig">&ndash;</b></div>
          <div class="fact"><span>Events</span><b id="r-evt">&ndash;</b></div>
        </div>
        <div class="empty" id="result-empty">
          <b>Nothing sent yet</b>
          Pick an employee and launch an attack. The engine's verdict lands here and on the analyst dashboard within seconds.
        </div>
        <div class="open hidden" id="r-open-row">
          <span class="mono" id="r-id"></span>
          <a class="btn btn-brand btn-sm" id="r-open" target="_blank" rel="noopener">Open in the analyst dashboard</a>
        </div>
      </div>

      <div class="band">
        <h2>How far the attack got</h2>
        <div class="chain" id="r-chain"></div>
      </div>

      <div class="band two">
        <div>
          <h2>Risk after each step</h2>
          <div class="climb" id="r-climb"></div>
          <div class="climb-x" id="r-climb-x"></div>
        </div>
        <div>
          <h2>Automated response</h2>
          <dl class="kv" id="r-mit"><dt>Status</dt><dd class="muted-dd">Not triggered</dd></dl>
        </div>
      </div>

      <div class="band">
        <h2>Activity</h2>
        <div class="log" id="log" aria-live="polite"></div>
        <div class="err hidden" id="act-err" role="alert"></div>
      </div>
    </div>

  </div>
</main>

<script>
(function () {
  "use strict";
  var API = "/api/v1";
  var params = new URLSearchParams(location.search);
  var DASHBOARD = params.get("dashboard") || (location.protocol + "//" + location.hostname + ":5173");
  var STEP_DELAY_MS = 2500;

  var STEPS = [
    { id: "offhours_logon",      title: "Off-hours logon",               stage: "Staging",      detail: "Logs on well outside the working window learned from 9 weeks of history." },
    { id: "usb_connect_foreign", title: "USB drive on a colleague's PC", stage: "Staging",      detail: "Plugs removable media into a machine this employee never uses." },
    { id: "file_copy_burst",     title: "Copy 45 files to the USB",      stage: "Collection",   detail: "A burst of spreadsheets, PDFs and archives in about six minutes." },
    { id: "usb_disconnect",      title: "Unplug the USB drive",          stage: "Staging",      detail: "Removes the drive once the copy is done." },
    { id: "leak_upload",         title: "Upload to a paste site",        stage: "Exfiltration", detail: "Three uploads to pastebin.com: financials, contracts, roadmap." }
  ];
  var STAGES = ["Context", "Recon", "Staging", "Collection", "Exfiltration", "Evasion"];
  var LANES = { AUTO_FLAG: "Auto-flag", ANALYST_REVIEW: "Analyst review", MONITOR: "Monitor", SUPPRESSED: "Suppressed" };

  var $ = function (id) { return document.getElementById(id); };
  var busy = false, stopRequested = false;
  var roster = [], currentUser = null;
  var chainActive = false, history = [], doneSteps = {};
  var shownRisk = 0, timer = null;

  /* ---------- helpers ---------- */
  function show(el, on) { el.classList.toggle("hidden", !on); }
  function now() { return new Date().toTimeString().slice(0, 8); }
  function log(msg, kind) {
    var line = document.createElement("div");
    var ts = document.createElement("span"); ts.className = "ts"; ts.textContent = now();
    var body = document.createElement("span"); if (kind) body.className = kind; body.textContent = msg;
    line.appendChild(ts); line.appendChild(body);
    var box = $("log"); box.appendChild(line); box.scrollTop = box.scrollHeight;
  }
  function laneColor(lane) {
    return lane === "AUTO_FLAG" ? "var(--alarm)" : lane === "ANALYST_REVIEW" ? "var(--caution)" : (lane === "MONITOR" || lane === "SUPPRESSED") ? "var(--calm)" : "var(--muted)";
  }
  function errText(data, status) {
    if (data && (data.detail || data.title)) return typeof data.detail === "string" ? data.detail : (data.title || JSON.stringify(data.detail));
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
  var reduceMotion = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;

  function countTo(target) {
    var el = $("r-risk"), from = shownRisk, t0 = performance.now(), dur = reduceMotion ? 0 : 700;
    function paint(v) {
      el.textContent = v.toFixed(1);
      var s = document.createElement("small"); s.textContent = "/ 100"; el.appendChild(s);
    }
    function frame(t) {
      var k = dur ? Math.min(1, (t - t0) / dur) : 1, e = 1 - Math.pow(1 - k, 3);
      paint(from + (target - from) * e);
      if (k < 1) requestAnimationFrame(frame); else shownRisk = target;
    }
    requestAnimationFrame(frame);
  }

  /* ---------- engine status ---------- */
  function checkHealth() {
    call("GET", "/health").then(function (h) {
      $("engine-dot").className = "dot ok";
      $("engine-text").textContent = "Engine online, " + h.engine.rules_loaded + " rules";
    }, function () {
      $("engine-dot").className = "dot bad";
      $("engine-text").textContent = "Engine unreachable";
    });
  }

  /* ---------- views ---------- */
  function showSignin() {
    show($("signin-view"), true); show($("console-view"), false);
    show($("user-text"), false); show($("logout-btn"), false);
    setTimeout(function () { $("u").focus(); }, 0);
  }
  function showConsole(account) {
    $("user-text").textContent = account.display_name + " (" + account.role.replace(/_/g, " ") + ")";
    show($("signin-view"), false); show($("console-view"), true);
    show($("user-text"), true); show($("logout-btn"), true);
  }

  /* ---------- steps timeline ---------- */
  function renderSteps(runningId) {
    var ol = $("steps"); ol.innerHTML = "";
    STEPS.forEach(function (s, i) {
      var li = document.createElement("li");
      li.className = "step" + (doneSteps[s.id] ? " done" : "") + (runningId === s.id ? " running" : "");
      var pin = document.createElement("div"); pin.className = "pin"; pin.innerHTML = doneSteps[s.id] ? "&#10003;" : "";
      var body = document.createElement("div");
      var t = document.createElement("div"); t.className = "t"; t.textContent = s.title;
      var st = document.createElement("span"); st.className = "stage"; st.textContent = s.stage; t.appendChild(st);
      var d = document.createElement("div"); d.className = "d"; d.textContent = s.detail;
      body.appendChild(t); body.appendChild(d);
      var b = document.createElement("button"); b.type = "button"; b.className = "btn btn-line btn-sm"; b.disabled = busy;
      b.textContent = runningId === s.id ? "Sending" : (doneSteps[s.id] ? "Send again" : "Send");
      b.addEventListener("click", function () { runSteps([i]); });
      li.appendChild(pin); li.appendChild(body); li.appendChild(b);
      ol.appendChild(li);
    });
  }

  function setBusy(on, label) {
    busy = on;
    ["autoplay-btn", "low-btn", "high-btn", "reset-btn", "user-pick"].forEach(function (id) { $(id).disabled = on; });
    var st = $("state");
    if (on) { st.innerHTML = '<span class="busy"><span class="spin"></span><span></span></span>'; st.querySelector(".busy span:last-child").textContent = label || "Scoring"; }
  }
  function idle(text) { $("state").innerHTML = ""; var s = document.createElement("span"); s.textContent = text; $("state").appendChild(s); }
  function startTimer(label) {
    var t0 = Date.now();
    setBusy(true, label + " (0.0s)");
    timer = setInterval(function () {
      var el = $("state").querySelector(".busy span:last-child");
      if (el) el.textContent = label + " (" + ((Date.now() - t0) / 1000).toFixed(1) + "s)";
    }, 100);
    return t0;
  }
  function stopTimer() { clearInterval(timer); timer = null; }

  /* ---------- verdict ---------- */
  function renderResult(data, label) {
    var list = (data && data.incidents_today) || [];
    var inc = list.length ? list.slice().sort(function (a, b) { return b.risk - a.risk; })[0] : null;
    var lane = inc ? inc.triage_lane : "NONE";
    var risk = inc ? inc.risk : 0;
    history.push({ label: label, risk: risk });

    countTo(risk);
    $("r-fill").style.width = Math.max(0, Math.min(100, risk)) + "%";
    $("r-fill").style.background = laneColor(lane);
    $("r-risk").style.color = lane === "NONE" ? "" : laneColor(lane);
    $("r-lane").className = "lane " + lane;
    $("r-lane").textContent = inc ? (LANES[lane] || lane) : "No incident yet";
    $("r-conf").textContent = inc ? inc.confidence.toFixed(2) : "–";
    $("r-sig").textContent = inc ? inc.signal_count : "0";
    $("r-evt").textContent = inc ? inc.event_count : "0";
    show($("result-empty"), false);

    var chain = $("r-chain"); chain.innerHTML = "";
    STAGES.forEach(function (name, i) {
      var d = document.createElement("div"); d.className = "link-stage" + (inc && inc.stages.indexOf(i) !== -1 ? " on" : "");
      d.innerHTML = "<i></i>"; var s = document.createElement("span"); s.textContent = name; d.appendChild(s); chain.appendChild(d);
    });

    var climb = $("r-climb"), cx = $("r-climb-x"); climb.innerHTML = ""; cx.innerHTML = "";
    history.forEach(function (h) {
      var bar = document.createElement("div"); bar.className = "bar";
      var v = document.createElement("span"); v.className = "num"; v.textContent = Math.round(h.risk);
      var f = document.createElement("i"); f.style.height = Math.max(3, h.risk * 0.7) + "px";
      f.style.background = h.risk >= 70 ? "var(--alarm)" : h.risk >= 40 ? "var(--caution)" : "var(--calm)";
      bar.appendChild(v); bar.appendChild(f); climb.appendChild(bar);
      var lab = document.createElement("span"); lab.textContent = h.label; lab.title = h.label; cx.appendChild(lab);
    });

    var mit = $("r-mit"); mit.innerHTML = "";
    var m = inc && inc.mitigation;
    function row(k, v, cls) {
      var dt = document.createElement("dt"); dt.textContent = k;
      var dd = document.createElement("dd"); dd.textContent = v; if (cls) dd.className = cls;
      mit.appendChild(dt); mit.appendChild(dd);
    }
    if (m) {
      var ok = m.status === "SUCCESS";
      row("Action", ok ? "Isolation requested" : "Isolation " + String(m.status).toLowerCase(), ok ? "good" : "bad");
      row("Endpoint", String(m.isolation_status).replace(/_/g, " ").toLowerCase(), m.isolation_status === "SIMULATED_ISOLATED" ? "good" : "");
      row("Target", [m.target_type, m.target_value].filter(Boolean).join(" ") || "–");
      row("Threat weight", m.threat_weight + " (threshold " + m.threshold + ")");
    } else row("Status", "Not triggered");

    if (inc) {
      $("r-id").textContent = inc.incident_id;
      $("r-open").href = DASHBOARD + "/incidents/" + encodeURIComponent(inc.incident_id);
      show($("r-open-row"), true);
    } else show($("r-open-row"), false);
    idle("Last event " + data.injected_through.slice(11, 19));
    return inc;
  }

  function resetResultView() {
    history = []; doneSteps = {}; chainActive = false; shownRisk = 0;
    $("r-risk").innerHTML = "0<small>/ 100</small>"; $("r-risk").style.color = "";
    $("r-fill").style.width = "0"; $("r-lane").className = "lane"; $("r-lane").textContent = "No incident yet";
    ["r-conf", "r-sig", "r-evt"].forEach(function (id) { $(id).textContent = "–"; });
    $("r-chain").innerHTML = ""; STAGES.forEach(function (name) {
      var d = document.createElement("div"); d.className = "link-stage"; d.innerHTML = "<i></i>";
      var s = document.createElement("span"); s.textContent = name; d.appendChild(s); $("r-chain").appendChild(d);
    });
    $("r-climb").innerHTML = ""; $("r-climb-x").innerHTML = "";
    $("r-mit").innerHTML = "<dt>Status</dt><dd>Not triggered</dd>";
    show($("result-empty"), true); show($("r-open-row"), false); idle("Waiting for the first event");
  }

  /* ---------- actions ---------- */
  function handleErr(e) {
    if (e.status === 401) { log("Session expired. Sign in again.", "e"); showSignin(); return; }
    $("act-err").textContent = "That didn't go through: " + e.message + ". Try again, or reset the demo.";
    show($("act-err"), true); log("Failed: " + e.message, "e");
  }

  function inject(payload, label, stepId) {
    show($("act-err"), false);
    payload.user_id = currentUser.user_id;
    renderSteps(stepId);
    var t0 = startTimer("Scoring " + label.toLowerCase());
    log("Sent " + label.toLowerCase() + " as " + currentUser.user_id, "a");
    return call("POST", "/live-demo/inject", payload).then(function (data) {
      stopTimer();
      var secs = ((Date.now() - t0) / 1000).toFixed(1);
      var inc = renderResult(data, label);
      if (inc) log("Scored in " + secs + "s: risk " + inc.risk.toFixed(1) + ", confidence " + inc.confidence.toFixed(2) + ", " + (LANES[inc.triage_lane] || inc.triage_lane), inc.triage_lane === "AUTO_FLAG" ? "e" : "g");
      else log("Scored in " + secs + "s: no incident yet", "g");
      if (inc && inc.mitigation && inc.mitigation.status === "SUCCESS") log("Automated response: " + [inc.mitigation.target_type, inc.mitigation.target_value].filter(Boolean).join(" ") + " isolated (simulated)", "e");
      return data;
    }, function (e) { stopTimer(); throw e; });
  }

  function runSteps(indices) {
    if (busy || !currentUser) return Promise.resolve();
    stopRequested = false;
    var auto = indices.length > 1;
    if (auto) { resetResultView(); show($("stop-btn"), true); $("stop-btn").disabled = false; $("stop-btn").textContent = "Stop after this step"; }
    var p = Promise.resolve();
    indices.forEach(function (idx, n) {
      p = p.then(function () {
        if (stopRequested) return;
        var s = STEPS[idx];
        if (idx === 0 && !auto) { history = []; doneSteps = {}; }
        return inject({ actions: [s.id], continue_attack: idx !== 0 && chainActive }, s.title, s.id).then(function () {
          chainActive = true; doneSteps[s.id] = true; renderSteps(null); setBusy(false);
          if (auto && n < indices.length - 1 && !stopRequested) { setBusy(true, "Next step in " + (STEP_DELAY_MS / 1000) + "s"); return sleep(STEP_DELAY_MS); }
        });
      });
    });
    return p.catch(handleErr).then(function () {
      if (auto && stopRequested) log("Stopped.", "a");
      stopRequested = false; show($("stop-btn"), false); setBusy(false); renderSteps(null);
    });
  }

  function runSeverity(sev, label, doneIds) {
    if (busy || !currentUser) return;
    if (!(sev === "high" && chainActive)) resetResultView();   // escalating a low attack keeps its history
    inject({ severity: sev }, label, null).then(function () {
      doneIds.forEach(function (id) { doneSteps[id] = true; });
      chainActive = true;
    }).catch(handleErr).then(function () { setBusy(false); renderSteps(null); });
  }

  $("low-btn").addEventListener("click", function () { runSeverity("low", "Low attack", ["offhours_logon", "usb_connect_foreign"]); });
  $("high-btn").addEventListener("click", function () { runSeverity("high", "High attack", STEPS.map(function (x) { return x.id; })); });
  $("autoplay-btn").addEventListener("click", function () { runSteps([0, 1, 2, 3, 4]); });
  $("stop-btn").addEventListener("click", function () { stopRequested = true; $("stop-btn").disabled = true; $("stop-btn").textContent = "Stopping"; });

  $("reset-btn").addEventListener("click", function () {
    if (busy) return;
    show($("act-err"), false);
    setBusy(true, "Restoring the clean baseline");
    log("Resetting the demo", "a");
    call("POST", "/live-demo/reset").then(function () {
      resetResultView(); log("Reset done. Every injected event and incident is gone.", "g");
    }).catch(handleErr).then(function () { setBusy(false); renderSteps(null); });
  });

  /* ---------- employee picker ---------- */
  function selectUser(id, quiet) {
    currentUser = roster.filter(function (r) { return r.user_id === id; })[0] || roster[0];
    var i = roster.indexOf(currentUser);
    $("user-pick").value = currentUser.user_id;
    $("subj-name").textContent = "Employee " + currentUser.user_id;
    $("subj-role").textContent = currentUser.role + " in " + currentUser.department;
    $("route-own").textContent = currentUser.own_pc;
    $("route-for").textContent = roster[(i + 9) % roster.length].own_pc;
    resetResultView(); renderSteps(null);
    if (!quiet) log("Switched to " + currentUser.user_id, "a");
  }
  $("user-pick").addEventListener("change", function () { selectUser($("user-pick").value); });
  function loadRoster() {
    call("GET", "/live-demo/users").then(function (d) {
      roster = d.users;
      var sel = $("user-pick"); sel.innerHTML = "";
      roster.forEach(function (r) {
        var o = document.createElement("option"); o.value = r.user_id;
        o.textContent = r.user_id + ", " + r.role + " in " + r.department;
        sel.appendChild(o);
      });
      selectUser(d["default"], true);
    }, function (e) { if (e.status === 401) showSignin(); else log("Couldn't load employees: " + e.message, "e"); });
  }

  /* ---------- auth ---------- */
  $("login-form").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var u = $("u").value.trim(), pw = $("p").value;
    if (!u || !pw) return;
    var btn = $("login-btn"); btn.disabled = true; btn.textContent = "Signing in";
    show($("login-err"), false);
    call("POST", "/auth/login", { username: u, password: pw }).then(function (data) {
      $("p").value = ""; showConsole(data.account); loadRoster(); log("Signed in as " + data.account.username, "g");
    }, function (e) {
      $("login-err").textContent = e.status === 401 ? "That username or password is wrong." : "Couldn't sign in: " + e.message;
      show($("login-err"), true);
    }).then(function () { btn.disabled = false; btn.textContent = "Sign in"; });
  });
  $("logout-btn").addEventListener("click", function () {
    call("POST", "/auth/logout").catch(function () {}).then(function () { resetResultView(); showSignin(); });
  });

  /* ---------- boot ---------- */
  resetResultView(); renderSteps(null); checkHealth(); setInterval(checkHealth, 15000);
  call("GET", "/auth/me").then(function (acc) { showConsole(acc); loadRoster(); log("Session restored for " + acc.username, "g"); },
                               function () { showSignin(); });
})();
</script>
</body>
</html>
"""
