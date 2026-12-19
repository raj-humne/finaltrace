/* Block/allow flow against a tiny fake DOM: it checks our logic, not real browser behaviour. */
const test = require("node:test");
const assert = require("node:assert");
const { install } = require("../content.js");

const tick = () => new Promise((r) => setImmediate(r));

class Ev {
  constructor(type, init = {}) { this.type = type; Object.assign(this, init); this.stopped = false; this.defaultPrevented = false; }
  preventDefault() { this.defaultPrevented = true; }
  stopPropagation() { this.stopped = true; }
  stopImmediatePropagation() { this.stopped = true; }
}
class DT {
  constructor() { this.files = []; this.types = []; this.items = { add: (f) => this.files.push(f) }; }
  setData() {}
}

function setup({ check, maxBytes = 1000 } = {}) {
  const ours = {}, seen = [], notes = [], sent = [];
  const win = { Event: Ev, DragEvent: Ev, DataTransfer: DT, addEventListener: (t, fn) => { ours[t] = fn; } };
  // Dispatch: our window-capture listener first, then the "page" (unless we stopped the event).
  const element = (props) => Object.assign({
    dispatchEvent(e) {
      e.target = this;
      if (ours[e.type]) ours[e.type](e);
      if (!e.stopped) seen.push(e.type);
      return true;
    },
  }, props);
  install(win, {
    check: async (files) => {
      sent.push(files);
      return check ? check(files) : { decisions: files.map((f) => ({ name: f.name, allow: !f.name.startsWith("secret"), reason: "because" })) };
    },
    hash: async (f) => "hash-of-" + f.name,
    maxBytes: async () => maxBytes,
    notify: (lines, title) => notes.push({ lines, title }),
  });
  const input = (...names) => {
    const el = element({ tagName: "INPUT", type: "file", files: names.map((n) => ({ name: n, size: 5 })), form: element({}) });
    Object.defineProperty(el, "value", { set() { el.files = []; } });
    return el;
  };
  return { ours, seen, notes, sent, element, input };
}

async function settle() { for (let i = 0; i < 5; i++) await tick(); }

test("blocked selection: page sees nothing, input is cleared, message shown", async () => {
  const t = setup(), el = t.input("ok.txt", "secret.txt");
  el.dispatchEvent(new Ev("input"));
  el.dispatchEvent(new Ev("change"));
  await settle();
  assert.deepStrictEqual(t.seen, []);
  assert.strictEqual(el.files.length, 0);
  assert.deepStrictEqual(t.notes[0].lines, ["secret.txt: because"]);
  assert.strictEqual(t.sent.length, 1);
});

test("allowed selection: replayed once, nothing shown, only name/size/hash sent", async () => {
  const t = setup(), el = t.input("ok.txt");
  el.dispatchEvent(new Ev("input"));
  el.dispatchEvent(new Ev("change"));
  assert.deepStrictEqual(t.seen, []);
  await settle();
  assert.deepStrictEqual(t.seen, ["input", "change"]);
  assert.strictEqual(t.notes.length, 0);
  assert.deepStrictEqual(t.sent[0], [{ name: "ok.txt", size: 5, sha256: "hash-of-ok.txt" }]);
});

test("files above the cap are sent without a hash", async () => {
  const t = setup({ maxBytes: 1 }), el = t.input("ok.txt");
  el.dispatchEvent(new Ev("change"));
  await settle();
  assert.deepStrictEqual(t.sent[0], [{ name: "ok.txt", size: 5 }]);
});

test("if the background worker fails the page still gets the file", async () => {
  const t = setup({ check: () => { throw new Error("Extension context invalidated"); } }), el = t.input("secret.txt");
  el.dispatchEvent(new Ev("change"));
  await settle();
  assert.deepStrictEqual(t.seen, ["input", "change"]);
});

test("submit is held while a check is pending", async () => {
  const t = setup(), el = t.input("ok.txt");
  el.dispatchEvent(new Ev("change"));
  const submit = new Ev("submit", { target: el.form });
  t.ours.submit(submit);
  assert.ok(submit.defaultPrevented && submit.stopped);
  await settle();
  const later = new Ev("submit", { target: el.form });
  t.ours.submit(later);
  assert.ok(!later.defaultPrevented);
});

test("drop: blocked never reaches the page; allowed is replayed", async () => {
  for (const [name, expected] of [["secret.txt", ["dragleave"]], ["ok.txt", ["drop"]]]) {
    const t = setup(), zone = t.element({ tagName: "DIV" });
    const drop = new Ev("drop", { dataTransfer: { files: [{ name, size: 5 }], types: ["Files"], items: [] } });
    zone.dispatchEvent(drop);
    assert.ok(drop.defaultPrevented);
    await settle();
    assert.deepStrictEqual(t.seen, expected);
  }
});

test("a drop without files is left alone", () => {
  const t = setup(), zone = t.element({ tagName: "DIV" });
  const drop = new Ev("drop", { dataTransfer: { files: [], types: ["text/plain"] } });
  zone.dispatchEvent(drop);
  assert.ok(!drop.defaultPrevented);
  assert.deepStrictEqual(t.seen, ["drop"]);
});
