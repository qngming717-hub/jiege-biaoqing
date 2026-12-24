const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const workerSrc = fs.readFileSync(path.join(__dirname, "../../extension/background.js"), "utf8");

function boot(state = {}, tabs = [{ id: 7, url: "https://www.douyin.com/chat" }]) {
  let now = 2000000;
  const alarms = new Map();
  const scans = [];
  const reloads = [];
  const listeners = {};
  const event = (name) => ({ addListener: (fn) => { listeners[name] = fn; } });

  const scanner = {
    scanAllDouyinTabs: async (_, repair) => {
      scans.push(Boolean(repair));
      return { ok: true, skipped: false };
    },
    lastProgressAt: () => 0,
    appendProbe: async () => {},
    postBackend: async () => ({ ok: true, data: { command: null } }),
  };

  const chrome = {
    alarms: {
      get: async (name) => alarms.get(name),
      create: async (name, options) => alarms.set(name, options),
      onAlarm: event("alarm"),
    },
    tabs: { query: async () => tabs, reload: async (id) => reloads.push(id) },
    runtime: {
      onStartup: event("startup"),
      onInstalled: event("install"),
      onMessage: event("message"),
      reload: () => reloads.push("extension"),
    },
    storage: {
      local: {
        get: async () => structuredClone(state),
        set: async (value) => Object.assign(state, structuredClone(value)),
      },
    },
  };

  const ctx = vm.createContext({
    importScripts() {},
    chrome,
    __DY_SCANNER__: scanner,
    Date: { now: () => now },
    setTimeout,
    clearTimeout,
    console,
  });
  ctx.globalThis = ctx;
  vm.runInContext(workerSrc, ctx);

  const tick = async (ms) => {
    now += ms;
    await listeners.alarm({ name: "dy_scan_alarm" });
    await new Promise((resolve) => setImmediate(resolve));
  };
  return { tick, state, scans, reloads, scanner, alarms, listeners, time: () => now };
}

test("missing chat ticks trigger timer repair then bounded reload", async () => {
  const w = boot({ lastChatScanAt: 1980000 });
  await w.tick(30000);
  assert.equal(w.scans.at(-1), true);
  assert.deepEqual(w.reloads, []);
  for (let i = 0; i < 6; i++) await w.tick(30000);
  assert.deepEqual(w.reloads, ["extension"]);
  assert.ok(w.state.lastRecovery?.ts);
});

test("discarded chat tab is revived without refreshing unrelated pages", async () => {
  const w = boot({}, [{ id: 8, url: "https://www.douyin.com/chat", discarded: true }]);
  await w.tick(30000);
  await w.tick(30000);
  assert.deepEqual(w.reloads, [8]);
});

test("local control polling executes scan command and sends ack", async () => {
  const w = boot({ autoClickUnread: false, includeSelfMessages: true });
  let command = { id: 9, op: "scan" };
  const seen = [];
  w.scanner.postBackend = async (p, data) => {
    seen.push({ p, data });
    const reply = { ok: true, data: { command } };
    command = null;
    return reply;
  };
  await w.tick(30000);
  assert.ok(seen.some((s) => s.p === "/api/control" && s.data.ack === 9 && s.data.ok === true));
});
