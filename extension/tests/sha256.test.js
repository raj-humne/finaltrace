const test = require("node:test");
const assert = require("node:assert");
const nodeCrypto = require("node:crypto");
const sha = require("../lib/sha256.js");

const ref = (b) => nodeCrypto.createHash("sha256").update(b).digest("hex");

test("matches node:crypto across padding boundaries and above 64 KB", () => {
  for (const n of [0, 1, 3, 55, 56, 63, 64, 65, 119, 120, 1000, 65535, 65536, 200003]) {
    const b = nodeCrypto.randomBytes(n);
    assert.strictEqual(sha.hex(b), ref(b), "length " + n);
  }
});

test("incremental updates with uneven chunks give the same digest", () => {
  const b = nodeCrypto.randomBytes(5000);
  const h = sha.create();
  for (let i = 0, step = 1; i < b.length; i += step, step += 13) h.update(b.subarray(i, i + step));
  assert.strictEqual(h.hex(), ref(b));
});

test("hashBlob: subtle, JS fallback over several slices, and failing subtle agree", async () => {
  const b = nodeCrypto.randomBytes((1 << 21) + 17);
  const blob = new Blob([b]);
  assert.strictEqual(await sha.hashBlob(blob, nodeCrypto.webcrypto.subtle), ref(b));
  assert.strictEqual(await sha.hashBlob(blob, undefined), ref(b));
  assert.strictEqual(await sha.hashBlob(blob, { digest: async () => { throw new Error("no"); } }), ref(b));
});
