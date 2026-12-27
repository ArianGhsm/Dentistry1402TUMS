"use strict";
const assert = require("assert"), fs = require("fs"), path = require("path"), vm = require("vm");
const read = (name) => fs.readFileSync(path.join(__dirname, "../public_html/assets/site/scripts", name), "utf8");

const win = {};
vm.runInNewContext(read("chat-thread-window.js"), { window: win, Set, Array, JSON, String, Number, Math });
const state = { activeConversationId: "c", messages: new Map([[5, { id: 5, text: "a" }], [6, { id: 6, text: "b" }], [9, { id: 9, text: "mine" }]]), lastMessageId: 9, oldestMessageId: 5 };
const removed = [];
const api = win.Dent1402ChatThreadWindow.create({ state, messagesEl: null, messageList: () => [], removeMessageFromDom: (id) => { removed.push(id); state.messages.delete(id); } });

api.accept({ latestMessageId: 6, windowFrom: 5, windowVersion: "v1" }, "c", false);
let payload = api.addRequestParams({ full: "0", sinceId: "9" }, "c", false);
assert.strictEqual(payload.sinceId, "6", "a sent message must not move the sync cursor");
assert.deepStrictEqual([payload.windowFrom, payload.windowTo, payload.windowVersion], ["5", "6", "v1"]);

const fresh = api.reconcile([{ id: 5, text: "edited" }, { id: 7, text: "late" }], { windowRefresh: true, windowFrom: 5, latestMessageId: 7 });
assert.deepStrictEqual(Array.from(fresh, (m) => m.id), [5, 7]);
assert.deepStrictEqual(removed, [6], "a deleted message leaves; my newer one stays");

api.accept({ latestMessageId: 7, windowFrom: 5, windowVersion: "v2" }, "c", false);
state.messages.set(7, { id: 7, text: "late" });
api.reconcile([{ id: 5, text: "edited" }], { windowRefresh: true, windowFrom: 5, latestMessageId: 5 });
assert.deepStrictEqual(removed, [6, 7], "deleting the newest message removes it too; an unconfirmed send stays");

api.reset();
payload = api.addRequestParams({ full: "0", sinceId: "9" }, "c", false);
assert.strictEqual(payload.windowVersion, "", "an unconfirmed window asks for a refresh");
assert.strictEqual(api.addRequestParams({ full: "0", sinceId: "9" }, "other", false).sinceId, "0");

assert.strictEqual(api.remainingDraft("hello", "hello"), "");
assert.strictEqual(api.remainingDraft("hello and more", "hello"), "and more");
assert.strictEqual(api.remainingDraft("something else", "hello"), "something else");

// One polling loop, and none at all in a hidden tab.
let timers = 0;
const doc = { hidden: false };
const live = new Map();
const w2 = { location: { origin: "https://example.test" }, setTimeout: (fn) => { timers++; live.set(timers, fn); return timers; }, clearTimeout: (id) => live.delete(id) };
vm.runInNewContext(read("chat-realtime-transport.js"), { window: w2, document: doc, URL, Promise, Date, Math });
const s2 = { me: { loggedIn: true }, activeConversationId: "c", transportMode: "polling", pollIntervalMs: 5000, pollingTimer: null, pollInFlight: false };
let syncs = 0, transport;
const noop = () => {};
transport = w2.Dent1402ChatRealtimeTransport.create({
  CHAT_PRESENCE_HEARTBEAT_MS: 25000, MAX_POLL_MS: 8000, MIN_POLL_MS: 1000, state: s2, asObject: (v) => v, normalizeSpace: (v) => String(v || "").trim(),
  clamp: (n, a, b) => Math.max(a, Math.min(b, n)), toNumber: Number, syncConversation: () => { syncs++; transport.refreshTransportBinding(); return Promise.resolve(); }
});
(async () => {
  transport.startPolling();
  for (let round = 0; round < 5; round++) {
    assert.strictEqual(live.size, 1, "exactly one poll timer");
    const [id, fn] = live.entries().next().value;
    live.delete(id);
    fn();
    await new Promise((resolve) => setImmediate(resolve));
  }
  assert.strictEqual(syncs, 5);
  doc.hidden = true;
  transport.startPolling();
  assert.strictEqual(live.size, 0, "a hidden tab does not poll");
  console.log("Chat thread window checks passed.");
})().catch((error) => { console.error(error); process.exit(1); });
