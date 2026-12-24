/* Zone 2 (Local-First): MV3 Service Worker with 30s self-healing watchdog & local control polling. */
"use strict";

importScripts("dom_scanner.js", "scanner.js");
const scanner = globalThis.__DY_SCANNER__;

async function ensureAlarm(name, periodInMinutes) {
  const alarm = await chrome.alarms.get(name);
  if (alarm?.periodInMinutes !== periodInMinutes) {
    await chrome.alarms.create(name, { periodInMinutes });
  }
}

const CHECK_MS = 30000;
const STALL_MS = 90000;
const COOLDOWN_MS = 600000;
let lastAlarmCheck = 0;

async function installAlarms() {
  lastAlarmCheck = Date.now();
  await ensureAlarm("dy_scan_alarm", CHECK_MS / 60000);
}

async function scan(diagnostics, repairTimer = false) {
  try {
    return await scanner.scanAllDouyinTabs(diagnostics, repairTimer);
  } catch (err) {
    const error = /超时/.test(err?.message) ? "扫描超时，将自动重试" : "扫描异常，将自动重试";
    await chrome.storage.local.set({ scanStatus: { ts: Date.now(), detail: error } }).catch(() => {});
    return { ok: false, error };
  }
}

async function checkHealth() {
  const [tabs, state] = await Promise.all([
    chrome.tabs.query({ url: ["https://*.douyin.com/*"] }),
    chrome.storage.local.get(["lastChatScanAt", "stallSince", "lastReloadAt", "lastDiscardAt"]),
  ]);
  const chats = tabs.filter((tab) =>
    /^https:\/\/(?:[\w-]+\.)*douyin\.com\/chat(?:[/?#]|$)/i.test(tab.url || "")
  );
  const now = Date.now();
  const progress = Math.max(state.lastChatScanAt || 0, scanner.lastProgressAt());
  if (!chats.length || now - progress < 20000) {
    if (state.stallSince) await chrome.storage.local.set({ stallSince: 0 });
    return scan(false);
  }
  const tab = chats.find((t) => !t.discarded);
  if (!tab) {
    if (!state.lastDiscardAt || now - state.lastDiscardAt >= COOLDOWN_MS) {
      await chrome.tabs.reload(chats[0].id);
      await chrome.storage.local.set({
        lastDiscardAt: now,
        stallSince: 0,
        lastRecovery: { ts: now, detail: "已唤醒被浏览器释放的私信页" },
      });
    }
    return;
  }
  if (!state.stallSince || progress >= state.stallSince || now < state.stallSince) {
    await chrome.storage.local.set({
      stallSince: now,
      lastRecovery: { ts: now, detail: "私信扫描延迟，尝试重建计时器" },
    });
  } else if (
    now - state.stallSince >= STALL_MS &&
    (!state.lastReloadAt || now - state.lastReloadAt >= COOLDOWN_MS)
  ) {
    await chrome.storage.local.set({
      stallSince: 0,
      lastReloadAt: now,
      lastRecovery: { ts: now, detail: "扫描持续无进展，已请求重载扩展" },
    });
    chrome.runtime.reload();
    return;
  }
  return scan(false, true);
}

function bootstrap() {
  installAlarms().catch(() => {});
  return scan(false, true);
}

installAlarms().catch(() => {});
chrome.alarms.onAlarm.addListener((alarm) => {
  checkControls().catch(() => {});
  if (alarm?.name === "dy_scan_alarm") return checkHealth().catch(() => scan(false));
});
chrome.runtime.onInstalled.addListener(bootstrap);
chrome.runtime.onStartup.addListener(bootstrap);

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || !msg.action) return;
  if (msg.action === "scan_all_now") {
    scan(true).then(sendResponse);
    return true;
  }
  if (msg.action === "trigger_bg_scan") {
    if (sender.tab && !sender.frameId) {
      if (Date.now() - lastAlarmCheck >= 60000) installAlarms().catch(() => {});
      scan(false).finally(() => checkControls().catch(() => {}));
    }
    return;
  }
  if (msg.action === "probe" && msg.probe) {
    scanner.appendProbe(msg.probe);
  }
});

let checkingControls = false;
let nextControlCheck = 0;
async function checkControls() {
  if (checkingControls || Date.now() < nextControlCheck) return;
  checkingControls = true;
  nextControlCheck = Date.now() + 7000;
  try {
    const state = await chrome.storage.local.get(["autoClickUnread", "includeSelfMessages", "controlAck"]);
    const report = {
      unread: Boolean(state.autoClickUnread),
      include_self: state.includeSelfMessages === undefined ? true : Boolean(state.includeSelfMessages),
    };
    const reply = await scanner.postBackend("/api/control", { ...report, ...state.controlAck });
    if (!reply?.ok) return;
    if (state.controlAck) {
      await chrome.storage.local.set({ controlAck: null });
      return;
    }
    const cmd = reply.data?.command;
    if (!Number.isSafeInteger(cmd?.id)) return;
    const { id, op } = cmd;
    let ok = false;
    if (op === "reload") {
      await chrome.storage.local.set({ controlAck: { ack: id, ok: true } });
      chrome.runtime.reload();
      return;
    }
    if (op === "scan") {
      const result = await scan(true, true);
      ok = Boolean(result?.ok) && !result.skipped;
    } else if (op === "unread_on" || op === "unread_off") {
      report.unread = op === "unread_on";
      await chrome.storage.local.set({ autoClickUnread: report.unread });
      ok = true;
    }
    await chrome.storage.local.set({ controlAck: { ack: id, ok } });
    const ack = await scanner.postBackend("/api/control", { ...report, ack: id, ok });
    if (ack?.ok) await chrome.storage.local.set({ controlAck: null });
  } finally {
    checkingControls = false;
  }
}
