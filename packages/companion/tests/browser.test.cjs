// Minimal DOM/Fetch harness for view logic. This is not a real browser,
// accessibility or rendering test and never contacts an upstream service.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = fs.readFileSync(path.join(__dirname, "../twp_companion/assets/app.js"), "utf8");
const ids = ["world-select", "refresh", "world-message", "world-metrics", "before", "after",
  "compare", "compare-message", "change-metrics", "category-section", "category-rows",
  "filter", "history-rows", "history-message", "previous", "next", "page-status"];

class Element {
  constructor(tag = "div") {
    this.tag = tag;
    this.children = [];
    this.events = {};
    this._text = "";
    this._value = "";
    this.disabled = false;
    this.hidden = false;
    const classes = new Set();
    this.classList = {
      add: value => classes.add(value),
      toggle: (value, yes) => yes ? classes.add(value) : classes.delete(value),
      contains: value => classes.has(value),
    };
  }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return this._text + this.children.map(node => node.textContent).join(""); }
  // Fail any attempt to put remote strings into HTML.
  set innerHTML(_) { throw new Error("unsafe HTML assignment"); }
  get childElementCount() { return this.children.length; }
  set value(value) { this._value = String(value); }
  get value() { return this._value; }
  set selectedIndex(index) { this._value = index >= 0 ? this.children[index]?.value || "" : ""; }
  append(...nodes) {
    for (const node of nodes) {
      this.children.push(node);
      if (this.tag === "select" && this.children.length === 1) this._value = node.value;
    }
  }
  replaceChildren(...nodes) { this.children = []; this._text = ""; if (this.tag === "select") this._value = ""; this.append(...nodes); }
  addEventListener(name, callback) { this.events[name] = callback; }
  emit(name) { return this.events[name]?.(); }
}

function world(id, name = id) {
  return { id, name, status: "idle", memberCount: 3, onlinePlayerCount: 0, minecraftVersion: "example" };
}
function revisions(count = 3, prefix = "rev") {
  return Array.from({ length: count }, (_, n) => ({
    snapshotId: prefix + "-" + (count - n), createdAt: "2026-12-24T12:00:00Z",
    minecraftVersion: "example", fileCount: 10, totalSize: 1024, isLatest: n === 0,
  }));
}
function history(id, rows) {
  return { worldId: id, revisions: rows, defaultComparison: rows.length > 1 ?
    [rows[1].snapshotId, rows[0].snapshotId] : null };
}
function comparison(id, before, after) {
  const totals = { added: { files: 1, bytes: 42 }, removed: { files: 0, bytes: 0 },
    modified: { files: 1, beforeBytes: 7, afterBytes: 8 }, unchanged: { files: 2, bytes: 99 } };
  return { formatVersion: 1, worldId: id, beforeSnapshotId: before, afterSnapshotId: after,
    totals, categories: { regions: totals } };
}
function ok(value) { return { ok: true, status: 200, json: async () => value }; }
function failure(status) { return { ok: false, status }; }
function deferred() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
}
async function settle() {
  for (let i = 0; i < 5; i++) await new Promise(resolve => setImmediate(resolve));
}

function launch(responder) {
  const elements = Object.fromEntries(ids.map(id => [id, new Element(
    ["world-select", "before", "after"].includes(id) ? "select" : "div")]));
  const calls = [];
  const document = { getElementById: id => elements[id], createElement: tag => new Element(tag) };
  const fetch = async (target, options) => {
    calls.push(target);
    assert.equal(options.method, "GET");
    assert.equal(options.cache, "no-store");
    assert.equal(options.redirect, "error");
    assert.match(target, /^api\//);
    return responder(target);
  };
  vm.runInNewContext(script, { document, fetch, console, encodeURIComponent });
  return { el: elements, calls };
}

function normalResponder(rows, id = "world-a") {
  return target => {
    if (target === "api/worlds") return ok({ worlds: [world(id, "<img onerror=alert(1)>")] });
    if (target === "api/worlds/" + id + "/history") return ok(history(id, rows));
    const pieces = target.split("/");
    if (pieces.length === 6 && pieces[3] === "compare")
      return ok(comparison(pieces[2], pieces[4], pieces[5]));
    return failure(404);
  };
}

test("initial world, automatic comparison, safe labels and logical categories", async () => {
  const { el, calls } = launch(normalResponder(revisions()));
  await settle();
  assert.equal(el["world-select"].children[0].textContent, "<img onerror=alert(1)>");
  assert.match(el["world-metrics"].textContent, /Members3/);
  assert.match(el["change-metrics"].textContent, /Added1/);
  assert.equal(el["history-rows"].children.length, 3);
  assert.equal(el["category-rows"].children.length, 1);
  assert.equal(el["category-section"].hidden, false);
  assert.match(el["compare-message"].textContent, /rev-2 → rev-3/);
  assert.deepEqual(calls, ["api/worlds", "api/worlds/world-a/history", "api/worlds/world-a/compare/rev-2/rev-3"]);
});

test("timeline filter, bounded pages and explicit revision selection", async () => {
  const { el, calls } = launch(normalResponder(revisions(65)));
  await settle();
  assert.equal(el["history-rows"].children.length, 30);
  assert.equal(el["page-status"].textContent, "Page 1 of 3");
  el.next.emit("click");
  assert.equal(el["page-status"].textContent, "Page 2 of 3");
  el.filter.value = "rev-65";
  el.filter.emit("input");
  assert.equal(el["history-rows"].children.length, 1);
  assert.match(el["history-message"].textContent, /1 of 65/);
  el.before.value = "rev-2";
  el.after.value = "rev-1";
  el.before.emit("change");
  assert.equal(el["change-metrics"].children.length, 0);
  await el.compare.emit("click");
  await settle();
  assert.equal(calls.at(-1), "api/worlds/world-a/compare/rev-2/rev-1");
  assert.match(el["compare-message"].textContent, /rev-2 → rev-1/);
});

test("late history response cannot overwrite a different selected world", async () => {
  const slow = deferred();
  const { el, calls } = launch(target => {
    if (target === "api/worlds") return ok({ worlds: [world("world-a"), world("world-b")] });
    if (target === "api/worlds/world-a/history") return slow.promise;
    if (target === "api/worlds/world-b/history") return ok(history("world-b", revisions(3, "b")));
    if (target.includes("/world-b/compare/")) return ok(comparison("world-b", "b-2", "b-3"));
    return failure(404);
  });
  await settle();
  el["world-select"].value = "world-b";
  await el["world-select"].emit("change");
  await settle();
  slow.resolve(ok(history("world-a", revisions(2, "a"))));
  await settle();
  assert.match(el["history-rows"].textContent, /b-3/);
  assert.doesNotMatch(el["history-rows"].textContent, /a-2/);
  assert.equal(calls.some(value => value.includes("/world-a/compare/")), false);
});

test("failed history and empty worlds do not leave stale data enabled", async () => {
  let { el } = launch(target => target === "api/worlds" ? ok({ worlds: [world("world-a")] }) : failure(403));
  await settle();
  assert.match(el["history-message"].textContent, /Access denied/);
  assert.equal(el["history-rows"].children.length, 0);
  assert.equal(el.compare.disabled, true);
  ({ el } = launch(() => ok({ worlds: [] })));
  await settle();
  assert.equal(el["world-select"].disabled, true);
  assert.equal(el.compare.disabled, true);
  assert.equal(el["history-rows"].children.length, 0);
});

test("selection invalidates an outstanding comparison", async () => {
  const slow = deferred();
  const rows = revisions();
  const { el } = launch(target => {
    if (target === "api/worlds") return ok({ worlds: [world("world-a")] });
    if (target.endsWith("/history")) return ok(history("world-a", rows));
    if (target.endsWith("/rev-2/rev-3")) return slow.promise;
    if (target.endsWith("/rev-1/rev-3")) return ok(comparison("world-a", "rev-1", "rev-3"));
    return failure(404);
  });
  await settle();
  el.before.value = "rev-1";
  el.before.emit("change");
  await el.compare.emit("click");
  slow.resolve(ok(comparison("world-a", "rev-2", "rev-3")));
  await settle();
  assert.match(el["compare-message"].textContent, /rev-1 → rev-3/);
  assert.doesNotMatch(el["compare-message"].textContent, /rev-2 → rev-3/);
});
