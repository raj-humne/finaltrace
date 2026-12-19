"""Employee workspace: the page a staff member would use day to day.

It shows the employee their own work (home, files, share) and nothing about
security scoring; the analyst's view is the separate admin dashboard.

"Share to device" is a monitored share action: the employee picks files and a
connected USB device (a phone in file-transfer mode, or a pen drive), presses
Send, and the portal reports the file NAMES, SIZES and device to the engine
(POST /live-demo/endpoint-events). The browser cannot write to a phone, and
file contents are never read or uploaded: this records the share action. Real
copies to a pen drive are caught separately by the endpoint agent.
"""
from __future__ import annotations

LAPTOP_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>Employee Workspace</title>
<style>
  :root {
    --bg:#f4f6f9; --surface:#fff; --ink:#1c2733; --ink-2:#47566a; --muted:#7a8898; --line:#e1e6ec;
    --brand:#1d5fd1; --brand-ink:#fff; --brand-soft:#e8f0fd; --ok:#1f8a5f; --ok-soft:#e3f4ec; --bad:#c33a2f;
    --side:#14213d; --side-ink:#c9d4e6; --side-active:#22345c;
    --sans:"Segoe UI Variable Text","Segoe UI",system-ui,-apple-system,Roboto,sans-serif;
  }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#0e141c; --surface:#161e29; --ink:#e8eef5; --ink-2:#b4c1ce; --muted:#8190a0; --line:#243142;
            --brand:#6aa9f0; --brand-ink:#08121d; --brand-soft:#1b2c45; --ok:#3ec58d; --ok-soft:#14302a; --bad:#ec6a5f;
            --side:#0a1019; --side-ink:#aebccd; --side-active:#16233a; }
  }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--ink); font:14.5px/1.5 var(--sans); min-height:100vh; }
  .hidden { display:none !important; }
  .shell { display:grid; grid-template-columns:230px 1fr; min-height:100vh; }
  aside { background:var(--side); color:var(--side-ink); padding:20px 14px; display:flex; flex-direction:column; gap:4px; }
  aside .logo { font-weight:700; font-size:17px; color:#fff; padding:4px 10px 18px; }
  aside button { all:unset; cursor:pointer; padding:10px 12px; border-radius:8px; display:block; }
  aside button:hover { background:var(--side-active); }
  aside button[aria-current="page"] { background:var(--side-active); color:#fff; font-weight:600; }
  aside button:focus-visible { outline:2px solid #8bb4ff; }
  .main { display:flex; flex-direction:column; min-width:0; }
  .top { display:flex; align-items:center; gap:14px; padding:14px 28px; background:var(--surface); border-bottom:1px solid var(--line); }
  .top .who { margin-left:auto; text-align:right; line-height:1.25; } .top .who small { color:var(--muted); display:block; }
  .avatar { width:36px; height:36px; border-radius:50%; background:var(--brand-soft); color:var(--brand); display:grid; place-items:center; font-weight:700; }
  .linkbtn { background:none; border:1px solid var(--line); color:var(--ink-2); border-radius:8px; padding:7px 12px; font:inherit; cursor:pointer; }
  .content { padding:28px; max-width:980px; width:100%; }
  h1 { font-size:22px; margin:0 0 4px; } h2 { font-size:15px; margin:0 0 10px; }
  .sub { color:var(--muted); font-size:13.5px; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(260px,1fr)); gap:16px; margin-top:20px; }
  .card { background:var(--surface); border:1px solid var(--line); border-radius:12px; padding:18px 20px; }
  .btn { background:var(--brand); color:var(--brand-ink); border:0; border-radius:8px; padding:10px 18px; font:inherit; font-weight:600; cursor:pointer; }
  .btn[disabled] { opacity:.45; cursor:not-allowed; }
  .btn.ghost { background:var(--brand-soft); color:var(--brand); }
  button:focus-visible, .btn:focus-visible, input:focus-visible, select:focus-visible { outline:3px solid #1b6fd1; outline-offset:2px; }
  input[type=text], input[type=password], select { width:100%; padding:10px 12px; margin:6px 0 12px; border:1px solid var(--line); border-radius:8px; background:var(--bg); color:var(--ink); font:inherit; }
  table { width:100%; border-collapse:collapse; font-size:13.5px; }
  th { text-align:left; color:var(--muted); font-weight:600; padding:8px 8px; border-bottom:1px solid var(--line); }
  td { padding:9px 8px; border-bottom:1px solid var(--line); word-break:break-all; }
  .dev { display:flex; align-items:center; gap:10px; padding:10px 12px; border:1px solid var(--line); border-radius:10px; margin-bottom:8px; cursor:pointer; }
  .dev input { margin:0; }
  .dev.sel { border-color:var(--brand); background:var(--brand-soft); }
  .drop { display:block; margin-top:8px; border:2px dashed var(--line); border-radius:12px; padding:26px; text-align:center; color:var(--muted); cursor:pointer; }
  .drop:hover, .drop.over { border-color:var(--brand); color:var(--brand); }
  .done { background:var(--surface); border:1px solid var(--line); border-left:4px solid var(--ok); border-radius:12px; padding:18px 20px; margin-top:16px; }
  .blocked { margin-top:12px; padding:12px 14px; border:1px solid var(--bad); border-radius:10px; color:var(--bad); font-size:13.5px; word-break:break-word; }
  .tick { flex:none; width:34px; height:34px; border-radius:50%; background:var(--ok); color:#fff; display:grid; place-items:center; font-weight:700; font-size:17px; }
  .stats { display:grid; grid-template-columns:repeat(auto-fit,minmax(140px,1fr)); gap:10px; margin:16px 0 12px; }
  .stat { background:var(--bg); border:1px solid var(--line); border-radius:10px; padding:10px 14px; }
  .stat b { display:block; font-size:19px; line-height:1.3; } .stat small { color:var(--muted); }
  .sumbar { display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin:12px 0 6px; }
  .chip { background:var(--brand-soft); color:var(--brand); border-radius:999px; padding:3px 11px; font-size:12.5px; font-weight:600; }
  .scroll { max-height:240px; overflow:auto; border:1px solid var(--line); border-radius:10px; margin-top:8px; }
  .scroll table { margin:0; } .scroll th { position:sticky; top:0; background:var(--surface); }
  .scroll td:last-child, .scroll th:last-child { white-space:nowrap; }
  .err { color:var(--bad); font-size:13px; margin-top:8px; }
  .login { max-width:380px; margin:12vh auto; }
  .row { display:flex; gap:12px; align-items:center; flex-wrap:wrap; }
  @media (max-width:760px) { .shell { grid-template-columns:1fr; } aside { flex-direction:row; flex-wrap:wrap; } aside .logo { width:100%; } }
</style>
</head>
<body>
<div class="login card" id="signin">
  <h1>Employee Workspace</h1><p class="sub">Sign in to continue.</p>
  <form id="f"><label for="u">Username</label><input id="u" type="text" autocomplete="username">
    <label for="p">Password</label><input id="p" type="password" autocomplete="current-password">
    <button class="btn" type="submit">Sign in</button><div class="err hidden" id="e" role="alert"></div></form>
</div>

<div class="shell hidden" id="app">
  <aside aria-label="Main">
    <div class="logo">Workspace</div>
    <button data-v="home" aria-current="page">Home</button>
    <button data-v="share">Share files</button>
    <button data-v="links">Web links</button>
  </aside>
  <div class="main">
    <div class="top"><div class="who"><b id="name"></b><small id="role"></small></div><div class="avatar" id="av"></div>
      <button class="linkbtn" id="out">Sign out</button></div>
    <div class="content">

      <section id="v-home">
        <h1 id="hello">Welcome</h1><div class="sub" id="today"></div>
        <div class="grid">
          <div class="card"><h2>Share files</h2><p class="sub">Send files to a phone or USB drive connected to this laptop.</p>
            <button class="btn" id="goshare">Share files</button></div>
          <div class="card"><h2>Connected devices</h2><div id="home-devs" class="sub">Checking</div></div>
        </div>
        <div class="card" style="margin-top:16px"><h2>Recent activity</h2>
          <table><thead><tr><th>Time</th><th>Activity</th><th>Device</th></tr></thead><tbody id="recent"></tbody></table>
          <div class="sub" id="recent-none" style="padding-top:10px">Nothing yet.</div></div>
      </section>

      <section id="v-links" class="hidden">
        <h1>Web links</h1><div class="sub">Open a website from the workspace.</div>
        <div class="card" style="margin-top:18px">
          <form id="lf"><label for="url">Website address</label>
            <input id="url" type="text" placeholder="https://example.com" autocomplete="off">
            <div class="row"><button class="btn" type="submit">Open link</button><span class="sub">Opens in a new tab.</span></div>
            <div class="err hidden" id="lerr" role="alert"></div></form>
          <div class="row" style="margin-top:14px"><span class="sub">Quick links:</span>
            <button type="button" class="linkbtn ql" data-u="https://pastebin.com">pastebin.com</button>
            <button type="button" class="linkbtn ql" data-u="https://www.dropbox.com">dropbox.com</button>
            <button type="button" class="linkbtn ql" data-u="https://drive.google.com">drive.google.com</button></div>
        </div>
      </section>

      <section id="v-share" class="hidden">
        <h1>Share files</h1><div class="sub">Pick the files, pick where to send them, then press Send.</div>
        <div class="card" style="margin-top:18px">
          <h2>1. Files</h2>
          <label class="drop" id="drop" for="pick">Click to choose files, or drop them here<input id="pick" type="file" multiple class="hidden"></label>
          <div id="ft" class="hidden">
            <div class="sumbar"><b id="picksum"></b><span id="pickchips" class="sumbar" style="margin:0"></span>
              <button type="button" class="linkbtn" id="picktoggle" style="margin-left:auto"></button>
              <button type="button" class="linkbtn" id="pickclear">Clear all</button></div>
            <div class="scroll hidden" id="pickscroll"><table><thead><tr><th>Name</th><th>Type</th><th>Size</th><th></th></tr></thead><tbody id="files"></tbody></table></div>
          </div>
        </div>
        <div class="card" style="margin-top:16px">
          <h2>2. Send to</h2>
          <div id="devs"></div>
          <div class="sub" id="nodev">No device connected. Plug a phone or USB drive in with a cable. A phone must be set to file transfer.</div>
        </div>
        <div class="row" style="margin-top:16px"><button class="btn" id="send" disabled>Send</button><span class="sub" id="hint">Choose files and a device.</span></div>
        <div class="err hidden" id="senderr" role="alert"></div>
        <div class="done hidden" id="done" aria-live="polite">
          <div class="row" style="flex-wrap:nowrap"><div class="tick" aria-hidden="true">&#10003;</div>
            <div><b id="done-title" style="font-size:16px"></b><div class="sub" id="done-meta"></div></div></div>
          <div class="blocked hidden" id="done-blocked" role="alert"></div>
          <div class="stats" id="done-stats"></div>
          <div class="sumbar" id="done-types"></div>
          <button type="button" class="linkbtn" id="done-toggle"></button>
          <div class="scroll hidden" id="done-scroll"><table><thead><tr><th>File</th><th>Type</th><th>Size</th></tr></thead><tbody id="done-rows"></tbody></table></div>
        </div>
      </section>
    </div>
  </div>
</div>

<script>
(function () {
  var API = location.origin + "/api/v1", $ = function (i) { return document.getElementById(i); };
  var user = new URLSearchParams(location.search).get("user") || "AA0000", timer = null, picked = [], device = "", devices = [];
  var KIND = { usb_connect: "Device connected", usb_disconnect: "Device removed", file_copy: "Files sent", web_visit: "Opened link" };

  function call(method, path, body) {
    return fetch(API + path, { method: method, credentials: "include", headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined }).then(function (r) { return r.text().then(function (t) {
        var d = null; try { d = t ? JSON.parse(t) : null; } catch (e) {}
        if (!r.ok) { var er = new Error((d && d.detail) || "HTTP " + r.status); er.status = r.status; throw er; }
        return d; }); });
  }
  function td(text) { var c = document.createElement("td"); c.textContent = text; return c; }
  function fmtSize(n) { if (n == null) return ""; if (n < 1024) return n + " B"; if (n < 1048576) return (n / 1024).toFixed(1) + " KB"; return (n / 1048576).toFixed(1) + " MB"; }
  function ext(n) { var i = n.lastIndexOf("."); return i > 0 ? n.slice(i + 1).toUpperCase() : "File"; }

  function view(v) {
    ["home", "share", "links"].forEach(function (x) {
      $("v-" + x).classList.toggle("hidden", x !== v);
      var b = document.querySelector('aside [data-v="' + x + '"]'); if (x === v) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
    });
  }
  document.querySelectorAll("aside [data-v]").forEach(function (b) { b.addEventListener("click", function () { view(b.getAttribute("data-v")); }); });
  $("goshare").addEventListener("click", function () { view("share"); });

  function plural(n, w) { return n + " " + w + (n === 1 ? "" : "s"); }
  function sumOf(files) { return files.reduce(function (a, f) { return a + (f.size || 0); }, 0); }
  function chips(box, files) {
    var by = {}; files.forEach(function (f) { var e = ext(f.name); by[e] = (by[e] || 0) + 1; });
    box.textContent = "";
    Object.keys(by).sort(function (a, b) { return by[b] - by[a]; }).slice(0, 6).forEach(function (e) {
      var c = document.createElement("span"); c.className = "chip"; c.textContent = e + " x " + by[e]; box.appendChild(c); });
  }
  var pickOpen = false;
  function renderPicked() {
    var tb = $("files"); tb.textContent = "";
    picked.forEach(function (f, i) {
      var tr = document.createElement("tr"); tr.appendChild(td(f.name)); tr.appendChild(td(ext(f.name))); tr.appendChild(td(fmtSize(f.size)));
      var c = document.createElement("td"), x = document.createElement("button"); x.className = "linkbtn"; x.textContent = "Remove"; x.setAttribute("aria-label", "Remove " + f.name);
      x.addEventListener("click", function () { picked.splice(i, 1); renderPicked(); }); c.appendChild(x); tr.appendChild(c); tb.appendChild(tr);
    });
    $("picksum").textContent = plural(picked.length, "file") + ", " + fmtSize(sumOf(picked));
    chips($("pickchips"), picked);
    if (picked.length <= 4) pickOpen = true;
    $("pickscroll").classList.toggle("hidden", !pickOpen);
    $("picktoggle").textContent = pickOpen ? "Hide list" : "Show all " + picked.length;
    $("picktoggle").classList.toggle("hidden", picked.length <= 4);
    $("ft").classList.toggle("hidden", !picked.length); refreshSend();
  }
  $("picktoggle").addEventListener("click", function () { pickOpen = !pickOpen; renderPicked(); });
  $("pickclear").addEventListener("click", function () { picked = []; pickOpen = false; renderPicked(); });
  var HASH_CAP = 25 * 1048576;   // bigger files are checked by name only
  function hashFile(f) {         // SHA-256 in the browser; only the digest is ever sent, never the contents
    if (f.size > HASH_CAP || !(window.crypto && crypto.subtle)) return Promise.resolve("");
    return f.arrayBuffer().then(function (b) { return crypto.subtle.digest("SHA-256", b); }).then(function (d) {
      return Array.prototype.map.call(new Uint8Array(d), function (x) { return ("0" + x.toString(16)).slice(-2); }).join(""); })
      .catch(function () { return ""; });
  }
  function addFiles(list) { Array.prototype.forEach.call(list, function (f) { picked.push({ name: f.name, size: f.size, hash: hashFile(f) }); }); renderPicked(); }
  $("pick").addEventListener("change", function (e) { addFiles(e.target.files); e.target.value = ""; });
  var drop = $("drop");
  ["dragover", "dragenter"].forEach(function (n) { drop.addEventListener(n, function (e) { e.preventDefault(); drop.classList.add("over"); }); });
  ["dragleave", "drop"].forEach(function (n) { drop.addEventListener(n, function (e) { e.preventDefault(); drop.classList.remove("over"); }); });
  drop.addEventListener("drop", function (e) { addFiles(e.dataTransfer.files); });

  function renderDevices() {
    var box = $("devs"); box.textContent = "";
    if (devices.indexOf(device) < 0) device = devices.length === 1 ? devices[0] : "";
    devices.forEach(function (d) {
      var lab = document.createElement("label"), r = document.createElement("input"), t = document.createElement("span");
      lab.className = "dev" + (d === device ? " sel" : ""); r.type = "radio"; r.name = "dev"; r.checked = d === device;
      t.textContent = d + " (connected by USB)"; lab.appendChild(r); lab.appendChild(t);
      r.addEventListener("change", function () { device = d; renderDevices(); refreshSend(); }); box.appendChild(lab);
    });
    $("nodev").classList.toggle("hidden", devices.length > 0);
    $("home-devs").textContent = devices.length ? devices.join(", ") : "No devices connected.";
    refreshSend();
  }
  function refreshSend() {
    var ok = picked.length > 0 && !!device; $("send").disabled = !ok;
    $("hint").textContent = ok ? "Ready to send " + picked.length + " file" + (picked.length === 1 ? "" : "s") + " to " + device + "." : "Choose files and a device.";
  }
  $("send").addEventListener("click", function () {
    var files = picked.slice(), dev = device; $("send").disabled = true; $("senderr").classList.add("hidden");
    Promise.all(files.map(function (f) { return f.hash; })).then(function (hashes) {
      return call("POST", "/live-demo/endpoint-events", { user_id: user, pc_role: "foreign", events: [{
        kind: "file_copy", device: dev, via: "portal", filenames: files.map(function (f) { return f.name; }),
        sizes: files.map(function (f) { return f.size; }), hashes: hashes }] }); })
      .then(function (res) {
        var blocked = (res && res.blocked) || [], stopped = {};
        blocked.forEach(function (b) { stopped[b.name] = true; });
        var box = $("done-blocked"); box.textContent = ""; box.classList.toggle("hidden", !blocked.length);
        if (blocked.length) {
          var h = document.createElement("b"); h.textContent = plural(blocked.length, "file") + " blocked and not sent"; box.appendChild(h);
          blocked.slice(0, 8).forEach(function (b) { var l = document.createElement("div"); l.textContent = b.name + ": " + b.reason; box.appendChild(l); });
          files = files.filter(function (f) { return !stopped[f.name]; });
        }
        var rows = $("done-rows"); rows.textContent = "";
        files.forEach(function (f) { var tr = document.createElement("tr"); tr.appendChild(td(f.name)); tr.appendChild(td(ext(f.name))); tr.appendChild(td(fmtSize(f.size))); rows.appendChild(tr); });
        var total = sumOf(files), now = new Date();
        $("done-title").textContent = files.length ? plural(files.length, "file") + " sent to " + dev : "Nothing was sent to " + dev;
        $("done-meta").textContent = "Sent by " + $("name").textContent + " at " + now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) + " on " + now.toLocaleDateString();
        var st = $("done-stats"); st.textContent = "";
        [[String(files.length), "Files"], [fmtSize(total), "Total size"], [dev, "Device"]].forEach(function (p) {
          var d = document.createElement("div"), b = document.createElement("b"), s = document.createElement("small");
          d.className = "stat"; b.textContent = p[0]; s.textContent = p[1]; d.appendChild(b); d.appendChild(s); st.appendChild(d); });
        chips($("done-types"), files);
        var open = files.length <= 4, tg = $("done-toggle"), sc = $("done-scroll");
        function paintToggle() { sc.classList.toggle("hidden", !open); tg.textContent = open ? "Hide file list" : "Show all " + files.length + " files"; }
        tg.classList.toggle("hidden", files.length <= 4); tg.onclick = function () { open = !open; paintToggle(); }; paintToggle();
        $("done").classList.remove("hidden"); picked = []; pickOpen = false; renderPicked(); poll();
      }).catch(function (e) { $("senderr").textContent = "Couldn't send: " + e.message; $("senderr").classList.remove("hidden"); refreshSend(); });
  });

  function openLink(raw) {
    var u = (raw || "").trim(); $("lerr").classList.add("hidden");
    if (u && !/^[a-z][a-z0-9+.-]*:\/\//i.test(u)) u = "https://" + u;
    var ok = false; try { var x = new URL(u); ok = x.protocol === "http:" || x.protocol === "https:"; } catch (e) {}
    if (!ok) { $("lerr").textContent = "Enter a full website address, like https://example.com"; $("lerr").classList.remove("hidden"); return; }
    window.open(u, "_blank", "noopener");
    call("POST", "/live-demo/endpoint-events", { user_id: user, pc_role: "own", events: [{ kind: "web_visit", url: u, via: "portal" }] })
      .then(function () { $("url").value = ""; poll(); })
      .catch(function (e) { $("lerr").textContent = "Couldn't record the visit: " + e.message; $("lerr").classList.remove("hidden"); });
  }
  $("lf").addEventListener("submit", function (ev) { ev.preventDefault(); openLink($("url").value); });
  document.querySelectorAll(".ql").forEach(function (b) { b.addEventListener("click", function () { openLink(b.getAttribute("data-u")); }); });

  function paint(s) {
    var p = s.person || {}, nm = p.name || s.user_id;
    $("name").textContent = nm; $("role").textContent = [p.role, p.department].filter(Boolean).join(", ");
    $("av").textContent = nm.split(/\s+/).map(function (w) { return w[0]; }).slice(0, 2).join("").toUpperCase();
    var h = new Date().getHours(); $("hello").textContent = (h < 12 ? "Good morning, " : h < 18 ? "Good afternoon, " : "Good evening, ") + nm.split(" ")[0];
    $("today").textContent = new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
    var tb = $("recent"); tb.textContent = "";
    (s.activity || []).slice(0, 12).forEach(function (a) {
      var tr = document.createElement("tr"); var n = a.files && a.files.length ? " (" + a.files.length + ")" : "";
      tr.appendChild(td(a.ts)); tr.appendChild(td((KIND[a.kind] || a.kind) + n)); tr.appendChild(td(a.device || a.domain || "")); tb.appendChild(tr);
    });
    $("recent-none").classList.toggle("hidden", (s.activity || []).length > 0);
  }
  function poll() {
    call("GET", "/live-demo/endpoint-status?user_id=" + encodeURIComponent(user)).then(paint).catch(function (e) { if (e.status === 401) signedOut(); });
    call("GET", "/live-demo/endpoint-devices").then(function (d) { devices = d.devices || []; renderDevices(); }).catch(function () {});
  }
  function signedIn() { $("signin").classList.add("hidden"); $("app").classList.remove("hidden"); poll(); clearInterval(timer); timer = setInterval(poll, 3000); }
  function signedOut() { clearInterval(timer); $("signin").classList.remove("hidden"); $("app").classList.add("hidden"); }
  $("f").addEventListener("submit", function (ev) {
    ev.preventDefault(); $("e").classList.add("hidden");
    call("POST", "/auth/login", { username: $("u").value.trim(), password: $("p").value }).then(signedIn)
      .catch(function (e) { $("e").textContent = e.status === 401 ? "That username or password is wrong." : "Couldn't sign in: " + e.message; $("e").classList.remove("hidden"); });
  });
  $("out").addEventListener("click", function () { call("POST", "/auth/logout").catch(function () {}).then(signedOut); });
  call("GET", "/auth/me").then(signedIn).catch(signedOut);
})();
</script>
</body>
</html>
"""
