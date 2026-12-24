/* Zone 2 (Local-First): Local-only sticker capture coordinator (zero WeChat binding deps). */
"use strict";

(function (root) {
  const DEFAULT_SETTINGS = {
    backendUrl: "http://127.0.0.1:8765",
    apiToken: "",
    includeSelfMessages: true,
    autoClickUnread: false,
  };
  const MAX_PROBES = 50;
  const MAX_DEDUP = 1200;
  const ROTATION_INTERVAL_MS = 4000;
  const PAGE_TIMEOUT_MS = 8000;

  function getDomScanner() {
    if (root && root.__DY_DOM_SCANNER__) return root.__DY_DOM_SCANNER__;
    if (typeof require === "function") return require("./dom_scanner.js");
    throw new Error("dom_scanner.js not loaded");
  }

  async function bounded(promise, label) {
    let timer;
    try {
      return await Promise.race([
        promise,
        new Promise((_, reject) => {
          timer = setTimeout(() => reject(new Error(label + "超时")), PAGE_TIMEOUT_MS);
        }),
      ]);
    } finally {
      clearTimeout(timer);
    }
  }

  function runInPage(options) {
    return bounded(chrome.scripting.executeScript(options), "页面脚本");
  }

  function getStorage(keys) {
    return bounded(
      new Promise((resolve, reject) =>
        chrome.storage.local.get(keys, (data) => {
          if (chrome.runtime?.lastError) reject(new Error("读取扩展存储失败"));
          else resolve(data || {});
        })
      ),
      "读取扩展存储"
    );
  }

  function setStorage(obj) {
    return bounded(
      new Promise((resolve, reject) =>
        chrome.storage.local.set(obj, () => {
          if (chrome.runtime?.lastError) reject(new Error("写入扩展存储失败"));
          else resolve();
        })
      ),
      "写入扩展存储"
    );
  }

  async function getSettings() {
    const res = await getStorage(["backendUrl", "apiToken", "autoClickUnread", "includeSelfMessages"]);
    return {
      backendUrl: (res.backendUrl || DEFAULT_SETTINGS.backendUrl).replace(/\/+$/, ""),
      apiToken: String(res.apiToken || "").trim(),
      autoClickUnread: Boolean(res.autoClickUnread),
      includeSelfMessages:
        res.includeSelfMessages === undefined
          ? DEFAULT_SETTINGS.includeSelfMessages
          : Boolean(res.includeSelfMessages),
    };
  }

  async function pairWithCode(code, customBackendUrl) {
    const settings = await getSettings();
    const base = (customBackendUrl || settings.backendUrl || DEFAULT_SETTINGS.backendUrl)
      .trim()
      .replace(/\/+$/, "");
    const cleanCode = String(code || "").trim();
    if (!/^\d{6}$/.test(cleanCode)) {
      return { ok: false, error: "请输入 6 位数字配对码" };
    }
    try {
      const resp = await fetch(`${base}/api/pairing/exchange`, {
        method: "POST",
        signal: AbortSignal.timeout(8000),
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: cleanCode }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.api_token) {
        return { ok: false, error: data.detail || `配对失败 (HTTP ${resp.status})` };
      }
      const nextUrl = (data.backend_url || base).replace(/\/+$/, "");
      await setStorage({
        backendUrl: nextUrl,
        apiToken: data.api_token,
        lastBackendStatus: { ok: true, status: 200, path: "/api/pairing/exchange", ts: Date.now() },
      });
      return { ok: true, backendUrl: nextUrl };
    } catch (err) {
      return {
        ok: false,
        error: `无法连接本机后端 (${base})，请确认服务已启动`,
        detail: String(err),
      };
    }
  }

  async function postBackend(path, payload) {
    const { backendUrl, apiToken } = await getSettings();
    if (!apiToken) {
      return { ok: false, status: 0, unpaired: true, error: "尚未配对本机后端" };
    }
    try {
      const resp = await fetch(`${backendUrl}${path}`, {
        method: "POST",
        signal: AbortSignal.timeout(8000),
        headers: {
          "Content-Type": "application/json",
          "X-API-Token": apiToken,
        },
        body: JSON.stringify(payload),
      });
      const text = await resp.text();
      let data = null;
      try {
        data = JSON.parse(text);
      } catch (_) {}
      await setStorage({
        lastBackendStatus: {
          ok: resp.ok,
          status: resp.status,
          path,
          ts: Date.now(),
          snippet: text.slice(0, 120),
        },
      });
      return { ok: resp.ok, status: resp.status, data };
    } catch (err) {
      await setStorage({
        lastBackendStatus: {
          ok: false,
          status: 0,
          path,
          ts: Date.now(),
          snippet: String(err),
        },
      });
      return { ok: false, status: 0, error: String(err) };
    }
  }

  async function appendProbe(probe) {
    const res = await getStorage(["probeLogs"]);
    const logs = Array.isArray(res.probeLogs) ? res.probeLogs : [];
    logs.unshift(probe);
    if (logs.length > MAX_PROBES) logs.length = MAX_PROBES;
    await setStorage({ probeLogs: logs });
  }

  let scanInFlight = false;
  let progressAt = 0;
  let nextRotationAt = 0;

  function skippedScan() {
    return { ok: true, skipped: true, ingestedNow: 0, stickersFound: 0 };
  }

  async function scanAllDouyinTabs(diagnostics, repairTimer = false) {
    if (typeof navigator !== "undefined" && navigator.locks) {
      return navigator.locks.request("douyin-local-sticker-scan", { ifAvailable: true }, (lock) =>
        lock ? scanOnce(diagnostics, repairTimer) : skippedScan()
      );
    }
    return scanOnce(diagnostics, repairTimer);
  }

  async function scanOnce(diagnostics, repairTimer) {
    if (scanInFlight) return skippedScan();
    scanInFlight = true;
    const dom = getDomScanner();
    try {
      const { apiToken, autoClickUnread, includeSelfMessages } = await getSettings();
      if (!apiToken) {
        const msg = "尚未配对本机后端，请在电脑控制台点「配对扩展」获取 6 位配对码";
        await setStorage({ scanStatus: { detail: msg, ts: Date.now() } });
        return { ok: false, unpaired: true, error: msg, ingestedNow: 0, stickersFound: 0 };
      }

      const candidates = await bounded(
        chrome.tabs.query({ url: ["https://www.douyin.com/*", "https://douyin.com/*"] }),
        "读取标签页"
      );
      const chats = (candidates || []).filter((tab) =>
        /^https:\/\/(?:www\.)?douyin\.com\/chat(?:[/?#]|$)/i.test(tab.url || "")
      );
      const tabs = chats.length
        ? chats
        : (candidates || []).filter(
            (tab) => /^https:\/\/(?:www\.)?douyin\.com\//i.test(tab.url || "") && !tab.discarded && !tab.frozen
          );

      if (tabs.length === 0) {
        return {
          ok: false,
          error: "当前浏览器未打开抖音页面！请打开 https://www.douyin.com/chat 后重试",
          ingestedNow: 0,
          stickersFound: 0,
        };
      }

      tabs.sort((a, b) => Number(!!b.active) - Number(!!a.active));
      const store = await getStorage(["dedupKeys", "totalCapturedCount", "lastRecovery"]);
      const dedupList = Array.isArray(store.dedupKeys) ? store.dedupKeys : [];
      const dedupSet = new Set(dedupList);
      let totalCaptured = Number(store.totalCapturedCount || 0);

      function remember(k) {
        if (dedupSet.has(k)) return false;
        dedupSet.add(k);
        dedupList.push(k);
        if (dedupList.length > MAX_DEDUP) {
          const drop = dedupList.shift();
          dedupSet.delete(drop);
        }
        return true;
      }

      let stickersFound = 0;
      let ingestedNow = 0;
      let anyOnline = true;
      let switchAllowed = true;
      let switchTarget = null;
      let chatRead = false;
      const summaryParts = [];

      for (const tab of tabs) {
        if (!tab.id) continue;
        let frameResults = [];
        try {
          frameResults = await runInPage({
            target: { tabId: tab.id, frameIds: [0] },
            func: dom.collectDouyinChatFrame,
            args: [
              "collect",
              null,
              autoClickUnread,
              "",
              Date.now() + PAGE_TIMEOUT_MS,
              repairTimer,
              includeSelfMessages,
            ],
          });
        } catch (err) {
          summaryParts.push(err.message === "页面脚本超时" ? "页面扫描超时" : "页面扫描失败");
          await appendProbe({
            type: "exec-err",
            url: tab.url || "",
            ts: Date.now(),
            note: String(err).slice(0, 120),
          });
          continue;
        }

        for (const fr of frameResults || []) {
          const res = fr && fr.result;
          if (!res || res.expired) continue;
          if (!res.online) anyOnline = false;
          if (res.pathname.startsWith("/chat")) {
            if (fr.frameId === 0) chatRead = true;
            summaryParts.push(
              `私信(${includeSelfMessages ? "含自发" : "仅对方"},图=${res.stickers.length})`
            );
          }

          if (!res.online) {
            summaryParts.push("需要登录或安全验证");
            continue;
          }

          // Enrich message IDs & filter video covers / self-messages via MAIN-world React Fiber
          let fiberMeta = null;
          if (res.pathname.startsWith("/chat") && res.stickers.length > 0) {
            try {
              const [reply] = await runInPage({
                target: { tabId: tab.id, frameIds: [fr.frameId] },
                world: "MAIN",
                func: dom.readMessagePeers,
                args: [res.stickers.map(({ index, src }) => ({ index, src })), includeSelfMessages],
              });
              fiberMeta = reply?.result || null;
            } catch (_) {}
          }

          const urlCounts = Object.create(null);
          const scope = res.conversationId || res.senderKey || "chat";

          for (let i = 0; i < res.stickers.length; i++) {
            const stk = res.stickers[i];
            const meta = fiberMeta?.stickers?.[i];
            if (meta?.skip) continue;

            // Positive whitelist gate: candidate MUST belong to a verified real chat message
            // (either DOM message bubble proof or MAIN-world React Fiber IM message model).
            // Never ingest floating picker/overlay images that lack both proofs.
            const hasFiberProof = Boolean(meta?.verified);
            const hasDomProof = Boolean(stk.hasMessageDomProof);
            if (!hasFiberProof && !hasDomProof) continue;

            // Authoritative isSelf determination: prefer explicit Fiber isFromMe when verified;
            // fall back to bubble geometry only when DOM bubble proof exists or Fiber omits isFromMe.
            const isSelfMessage =
              hasFiberProof && typeof meta.isSelf === "boolean"
                ? meta.isSelf
                : Boolean(stk.isSelfSide);
            if (isSelfMessage && !includeSelfMessages) continue;

            stickersFound += 1;
            const msgIdFromFiber = meta?.id || stk.id || "";
            const cleanUrl = stk.src.split("?")[0];
            urlCounts[cleanUrl] = (urlCounts[cleanUrl] || 0) + 1;
            const occ = urlCounts[cleanUrl];
            const messageId = msgIdFromFiber
              ? `dm:${scope}:${msgIdFromFiber}`
              : `dm:${scope}:${cleanUrl}#${occ}`;

            if (dedupSet.has(messageId)) continue;

            let b64 = null;
            if (/^blob:/i.test(stk.src)) {
              try {
                const [media] = await runInPage({
                  target: { tabId: tab.id, frameIds: [fr.frameId] },
                  func: dom.collectDouyinChatFrame,
                  args: ["readBlob", stk.src],
                });
                b64 = media?.result || null;
              } catch (_) {}
            } else {
              b64 = await dom.fetchCdnImageAsBase64(stk.src);
            }

            const httpUrl = /^https?:\/\//i.test(stk.src) ? stk.src : null;
            if (!b64 && !httpUrl) {
              switchAllowed = false;
              continue;
            }

            const label = isSelfMessage
              ? `${res.senderNickname || "私信"} (我发出)`
              : res.senderNickname || "抖音私信";

            const postRes = await postBackend("/api/ingest/sticker", {
              douyin_msg_id: messageId,
              sender_label: label,
              source_type: "dm",
              image_url: httpUrl,
              image_base64: b64,
            });
            progressAt = Date.now();
            if (postRes.ok) {
              remember(messageId);
              if (postRes.data?.created === true) {
                ingestedNow += 1;
                totalCaptured += 1;
              }
            } else {
              switchAllowed = false;
            }
            await appendProbe({
              type: "sticker",
              url: stk.src,
              ts: Date.now(),
              note: `${postRes.ok ? (postRes.data?.created ? "已入库转码" : "已去重跳过") : "上传失败:" + postRes.status} (${label})`,
            });
          }

          if (
            autoClickUnread &&
            res.pathname.startsWith("/chat") &&
            res.canOpenUnread &&
            Date.now() >= nextRotationAt &&
            !switchTarget
          ) {
            switchTarget = {
              tabId: tab.id,
              frameId: fr.frameId,
              senderKey: res.senderKey,
              signature: res.signature,
            };
          }

          if (diagnostics && res.stickers.length === 0 && res.totalImgs > 0) {
            await appendProbe({
              type: "scan-debug",
              url: res.href,
              ts: Date.now(),
              note: `imgs=${res.totalImgs}, rejected=${(res.rejected || []).join(";") || "none"}`,
            });
          }
        }
      }

      await setStorage({ dedupKeys: dedupList, totalCapturedCount: totalCaptured });

      if (switchAllowed && switchTarget) {
        try {
          const [reply] = await runInPage({
            target: { tabId: switchTarget.tabId, frameIds: [switchTarget.frameId] },
            func: dom.collectDouyinChatFrame,
            args: [
              "openUnread",
              switchTarget.senderKey,
              switchTarget.signature,
              "",
              Date.now() + PAGE_TIMEOUT_MS,
              false,
              includeSelfMessages,
            ],
          });
          if (reply?.result?.opened) {
            nextRotationAt = Date.now() + ROTATION_INTERVAL_MS;
            summaryParts.push("已切换未读会话");
          }
        } catch (_) {}
      }

      const detail = `v${chrome.runtime?.getManifest?.().version || "2.0.0"} | ${summaryParts.join(" ") || "tabs=" + tabs.length}`;
      const ts = Date.now();
      await setStorage({
        scanStatus: { detail, ts },
        ...(chatRead ? { lastChatScanAt: ts } : {}),
      });
      await postBackend("/api/heartbeat", {
        online: anyOnline,
        captured_count: totalCaptured,
        detail,
      });

      return { ok: true, tabsChecked: tabs.length, stickersFound, ingestedNow, totalCaptured };
    } finally {
      scanInFlight = false;
      progressAt = 0;
    }
  }

  const api = {
    DEFAULT_SETTINGS,
    lastProgressAt: () => progressAt,
    getSettings,
    pairWithCode,
    postBackend,
    appendProbe,
    fetchCdnImageAsBase64: (...args) => getDomScanner().fetchCdnImageAsBase64(...args),
    scanAllDouyinTabs,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.__DY_SCANNER__ = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this);
