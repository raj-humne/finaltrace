/* Runs background.js with a stubbed chrome and fetch (no network). */
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const STDecision = require("../lib/decision.js");

const SECRET = "a".repeat(64);
const settle = async () => { for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r)); };

function load() {
  const store = {}, calls = [], server = { up: true };
  let onMessage;
  const noop = { addListener() {} };
  const chrome = {
    storage: { local: {
      get: async () => structuredClone(store),
      set: async (o) => { Object.assign(store, o); },
    }, onChanged: noop },
    runtime: { onMessage: { addListener: (fn) => { onMessage = fn; } } },
    alarms: { get: async () => undefined, create() {}, onAlarm: noop },
  };
  const fetch = async (url, init) => {
    if (!server.up) throw new TypeError("network");
    const body = init.body && JSON.parse(init.body);
    calls.push({ url, body, credentials: init.credentials });
    const json = url.endsWith("/protected-hashes") ? { hashes: [SECRET], name_patterns: ["signing_keys*"] }
      : url.endsWith("/check-files") ? { decisions: body.files.map((f) => ({ name: f.name, allow: f.sha256 !== SECRET })) }
      : {};
    return { ok: true, json: async () => json };
  };
  const code = fs.readFileSync(path.join(__dirname, "..", "background.js"), "utf8");
  vm.runInNewContext(code, { chrome, fetch, STDecision, importScripts() {}, AbortController, setTimeout, clearTimeout, URL });
  const send = (files) => new Promise((resolve) =>
    onMessage({ type: "st-check", files }, { url: "https://mail.example.com/compose" }, resolve));
  return { store, calls, server, send };
}

test("startup caches the protected list; a check is sent with cookies and reported", async () => {
  const t = load();
  await settle();
  assert.deepStrictEqual(Array.from(t.store.policy.hashes), [SECRET]);
  const res = await t.send([{ name: "renamed.txt", size: 3, sha256: SECRET }]);
  await settle();
  assert.deepStrictEqual([res.offline, res.decisions[0].allow], [false, false]);
  assert.ok(t.calls.every((c) => c.credentials === "include"));
  const report = t.calls.find((c) => c.url === "http://127.0.0.1:8000/api/v1/live-demo/endpoint-events").body;
  assert.deepStrictEqual(JSON.parse(JSON.stringify(report)), { user_id: "AA0000", pc_role: "own", events: [{
    kind: "file_copy", via: "extension", device: "mail.example.com",
    filenames: ["renamed.txt"], hashes: [SECRET], sizes: [3] }] });
});

test("API down: the cached secret hash still blocks, everything else passes", async () => {
  const t = load();
  await settle();
  t.server.up = false;
  const res = await t.send([{ name: "x.bin", size: 1, sha256: SECRET }, { name: "menu.txt", size: 1 }]);
  assert.strictEqual(res.offline, true);
  assert.deepStrictEqual(Array.from(res.decisions, (d) => d.allow), [false, true]);
});
