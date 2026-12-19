/* Service worker: the only part that talks to the API. Receives names, sizes and hashes only. */
importScripts("lib/decision.js");

const DEFAULTS = { apiBase: "http://127.0.0.1:8000", userId: "AA0000" };
const TIMEOUT_MS = 8000;
const REFRESH_MS = 10 * 60 * 1000;

async function settings() {
  const s = await chrome.storage.local.get(["apiBase", "userId"]);
  return { apiBase: (s.apiBase || DEFAULTS.apiBase).replace(/\/+$/, ""), userId: s.userId || DEFAULTS.userId };
}

async function api(apiBase, path, body) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(apiBase + "/api/v1/live-demo" + path, {
      method: body ? "POST" : "GET",
      credentials: "include",
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
      signal: ctl.signal,
    });
    if (!res.ok) throw new Error("HTTP " + res.status);
    return await res.json();
  } finally {
    clearTimeout(timer);
  }
}

async function cachedPolicy(apiBase) {
  const { policy } = await chrome.storage.local.get("policy");
  return policy && policy.apiBase === apiBase ? policy : null;
}

async function refreshPolicy() {
  const { apiBase } = await settings();
  try {
    const p = await api(apiBase, "/protected-hashes");
    if (!Array.isArray(p.hashes) || !Array.isArray(p.name_patterns)) return;
    await chrome.storage.local.set({ policy: { apiBase, hashes: p.hashes, name_patterns: p.name_patterns, at: Date.now() } });
  } catch (e) {
    /* keep the previous cache */
  }
}

async function check(files, site) {
  const { apiBase } = await settings();
  const askServer = async (list) => {
    const out = [];
    for (let i = 0; i < list.length; i += 200) {   // server limit per request
      const chunk = list.slice(i, i + 200).map((f) => (f.sha256 ? { name: f.name, sha256: f.sha256 } : { name: f.name }));
      out.push(...(await api(apiBase, "/check-files", { files: chunk, site })).decisions);
    }
    return out;
  };
  const cache = await cachedPolicy(apiBase);
  const result = await STDecision.resolveDecisions(askServer, cache, files);
  if (!result.offline && (!cache || Date.now() - cache.at > REFRESH_MS)) refreshPolicy();
  return result;
}

async function report(files, device) {
  const { apiBase, userId } = await settings();
  try {
    await api(apiBase, "/endpoint-events", {
      user_id: userId,
      pc_role: "own",
      events: [{
        kind: "file_copy", via: "extension", device,
        filenames: files.map((f) => f.name),
        hashes: files.map((f) => f.sha256 || ""),
        sizes: files.map((f) => f.size),
      }],
    });
  } catch (e) {
    /* reporting never affects blocking */
  }
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || msg.type !== "st-check" || !Array.isArray(msg.files)) return false;
  let device = "";
  try { device = new URL(sender.url).hostname; } catch (e) { /* no url */ }
  check(msg.files, device || "local-page").then(
    (result) => { sendResponse(result); report(msg.files, device || "local-page"); },
    () => sendResponse(null)
  );
  return true;   // answer asynchronously
});

// Alarms survive the service worker being stopped; setInterval would not.
chrome.alarms.get("st-refresh").then((a) => { if (!a) chrome.alarms.create("st-refresh", { periodInMinutes: 10 }); });
chrome.alarms.onAlarm.addListener(refreshPolicy);
chrome.storage.onChanged.addListener((changes) => { if (changes.apiBase) refreshPolicy(); });
refreshPolicy();
