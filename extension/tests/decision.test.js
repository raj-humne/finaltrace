const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const nodeCrypto = require("node:crypto");
const D = require("../lib/decision.js");

const root = path.resolve(__dirname, "..", "..");
const demo = path.join(root, "data", "demo_files");
const SECRET = ["client_database_export.csv", "product_roadmap_2027.txt", "signing_keys_backup.txt"];
const hashOf = (n) => nodeCrypto.createHash("sha256").update(fs.readFileSync(path.join(demo, n))).digest("hex");

// The registered values, read from the server's own policy file.
const yaml = fs.readFileSync(path.join(root, "config", "protection.yaml"), "utf8");
const block = yaml.slice(yaml.indexOf("secret_files:"), yaml.indexOf("internal_domains:"));
const policy = {
  hashes: block.match(/\b[0-9a-f]{64}\b/g),
  name_patterns: Array.from(block.matchAll(/^\s*- "(.+)"/gm), (m) => m[1]),
};

test("demo set: exactly the three secret files are blocked", () => {
  const blocked = fs.readdirSync(demo).filter((n) => !D.decide(policy, n, hashOf(n)).allow);
  assert.deepStrictEqual(blocked.sort(), SECRET);
});

test("a renamed secret is blocked by hash, and hash wins over pattern", () => {
  const d = D.decide(policy, "holiday.txt", hashOf("client_database_export.csv").toUpperCase());
  assert.deepStrictEqual([d.allow, d.rule], [false, "hash"]);
  assert.strictEqual(D.decide(policy, "client_database.csv", hashOf("signing_keys_backup.txt")).rule, "hash");
});

test("pattern block is case-insensitive and uses the base name", () => {
  for (const n of ["Client_Database_v2.CSV", "C:\\x\\SIGNING_KEYS.txt", "a/b/product_roadmap"]) {
    assert.strictEqual(D.decide(policy, n).rule, "pattern", n);
  }
  assert.strictEqual(D.decide({ hashes: [], name_patterns: ["SECRET*"] }, "secret.txt").allow, false);
});

test("allow: ordinary names, and a pattern only in a folder name", () => {
  for (const n of ["team_lunch_menu.txt", "my_client_database.csv", "client_database/notes.txt"]) {
    assert.strictEqual(D.decide(policy, n, "0".repeat(64)).allow, true, n);
  }
});

test("glob edge cases", () => {
  const m = (p, s) => D.globToRegExp(p).test(s);
  assert.ok(m("a?c", "abc") && !m("a?c", "ac") && !m("a?c", "abbc"));
  assert.ok(m("*", "") && m("a*", "a") && m("*.txt", "x.txt") && !m("*.txt", "xtxt"));
  assert.ok(m("a+(b).c$", "a+(b).c$") && !m("a.c", "abc"));
  assert.ok(m("v[0-9]", "v1") && m("v[!0-9]", "va") && !m("v[!0-9]", "v1") && m("[abc", "[abc"));
});

test("offline: cached hash or pattern blocks and says so; the rest is allowed", () => {
  const out = D.offlineDecide(policy, [
    { name: "renamed.bin", sha256: hashOf("signing_keys_backup.txt") },
    { name: "product_roadmap_big.zip" },
    { name: "lunch.txt", sha256: "1".repeat(64) },
  ]);
  assert.deepStrictEqual(out.map((d) => d.allow), [false, false, true]);
  assert.match(out[0].reason, /offline/);
  assert.match(out[1].reason, /offline/);
});

test("offline with an empty cache allows everything", () => {
  for (const cache of [null, undefined, { hashes: [], name_patterns: [] }]) {
    assert.strictEqual(D.offlineDecide(cache, [{ name: "client_database_export.csv" }])[0].allow, true);
  }
});

test("resolveDecisions: server answer wins; errors and bad answers fall back to the cache", async () => {
  const files = [{ name: "client_database_export.csv" }];
  const ok = await D.resolveDecisions(async () => [{ name: files[0].name, allow: true }], policy, files);
  assert.deepStrictEqual([ok.offline, ok.decisions[0].allow], [false, true]);
  const failures = [
    async () => { throw new Error("HTTP 401"); },
    async () => { throw new TypeError("network"); },
    async () => [],
    async () => undefined,
  ];
  for (const ask of failures) {
    const r = await D.resolveDecisions(ask, policy, files);
    assert.deepStrictEqual([r.offline, r.decisions[0].allow], [true, false]);
  }
});
