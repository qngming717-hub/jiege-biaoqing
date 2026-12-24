/* Chat page heartbeat & DOM mutation wake-up for Douyin Web IM. */
(function () {
  "use strict";

  const parser = globalThis.__DY_PARSER__;
  if (!parser) return;

  const MSG_SOURCE = "dy-sticker-hook";
  let urlKeywords = parser.DEFAULT_URL_KEYWORDS;
  let autoClickUnread = false;

  chrome.storage.local.get(["urlKeywords", "autoClickUnread"], (res) => {
    autoClickUnread = Boolean(res.autoClickUnread);
    if (Array.isArray(res.urlKeywords) && res.urlKeywords.length) {
      urlKeywords = res.urlKeywords;
    }
  });

  chrome.storage.onChanged.addListener((changes) => {
    if (changes.autoClickUnread) autoClickUnread = Boolean(changes.autoClickUnread.newValue);
    if (changes.urlKeywords && Array.isArray(changes.urlKeywords.newValue)) {
      urlKeywords = changes.urlKeywords.newValue;
    }
  });

  function wakeScanner() {
    try {
      chrome.runtime.sendMessage({ action: "trigger_bg_scan" }).catch(() => {});
    } catch (_) {}
  }

  // Keeps the short cadence alive even when the MV3 service worker is suspended.
  if (window.top === window && !globalThis.__DY_CHAT_TICK__) {
    globalThis.__DY_CHAT_TICK__ = setInterval(() => {
      if (/^\/chat(?:\/|$)/.test(location.pathname)) wakeScanner();
    }, 4500);
  }

  let mutTimer = null;
  let lastDomWake = 0;
  function notifyDomChanged() {
    if (mutTimer) return;
    mutTimer = setTimeout(() => {
      mutTimer = null;
      if (autoClickUnread && /^\/chat(?:\/|$)/.test(location.pathname) && Date.now() - lastDomWake < 1500) return;
      lastDomWake = Date.now();
      wakeScanner();
    }, 500);
  }

  window.addEventListener("DOMContentLoaded", () => {
    if (document.body) {
      new MutationObserver(notifyDomChanged).observe(document.body, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ["aria-label", "aria-selected", "data-unread-count", "src"],
      });
    }
    notifyDomChanged();
  });

  window.addEventListener("message", (ev) => {
    if (ev.source !== window || !ev.data || ev.data.source !== MSG_SOURCE) return;
    const { type, url, bodyText, ts } = ev.data;
    if (!parser.matchesImUrl(url, urlKeywords)) return;
    if (type === "ws-binary") return;
    try {
      const parsed = JSON.parse(bodyText);
      const events = parser.extractEventsFromPayload(parsed, new Set(), { includeSelfMessages: true });
      if (events.length > 0) {
        chrome.runtime.sendMessage({
          action: "probe",
          probe: { type, url, ts, note: `json-events:${events.length}` },
        }).catch(() => {});
        notifyDomChanged();
      }
    } catch (_) {}
  });
})();
