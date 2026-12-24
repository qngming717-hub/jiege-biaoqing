/* Read-only MAIN-world network probe for Douyin Web IM sticker metadata. */
(function () {
  "use strict";
  if (window.__DY_STICKER_HOOK_INSTALLED__) return;
  window.__DY_STICKER_HOOK_INSTALLED__ = true;

  const MSG_SOURCE = "dy-sticker-hook";

  function emit(type, url, bodyText, extra) {
    try {
      window.postMessage(
        {
          source: MSG_SOURCE,
          type,
          url: String(url || ""),
          bodyText: typeof bodyText === "string" ? bodyText.slice(0, 500_000) : "",
          extra: extra || null,
          ts: Date.now(),
        },
        "*"
      );
    } catch (_) {}
  }

  // 1. Read-only fetch wrapper
  const origFetch = window.fetch;
  if (typeof origFetch === "function") {
    window.fetch = function (...args) {
      const reqUrl = typeof args[0] === "string" ? args[0] : (args[0] && args[0].url) || "";
      return origFetch.apply(this, args).then((resp) => {
        try {
          const ct = (resp.headers && resp.headers.get("content-type")) || "";
          if (ct.includes("json") || ct.includes("text")) {
            resp
              .clone()
              .text()
              .then((text) => emit("fetch", reqUrl, text))
              .catch(() => {});
          }
        } catch (_) {}
        return resp;
      });
    };
  }

  // 2. Read-only XMLHttpRequest wrapper
  const origOpen = XMLHttpRequest.prototype.open;
  const origSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (method, url) {
    this.__dyUrl = url;
    return origOpen.apply(this, arguments);
  };
  XMLHttpRequest.prototype.send = function () {
    this.addEventListener("load", function () {
      try {
        if (!this.responseType || this.responseType === "text") {
          emit("xhr", this.__dyUrl || this.responseURL, this.responseText);
        }
      } catch (_) {}
    });
    return origSend.apply(this, arguments);
  };

  // 3. Read-only WebSocket probe
  const OrigWS = window.WebSocket;
  if (typeof OrigWS === "function") {
    function WrappedWS(url, protocols) {
      const ws = protocols !== undefined ? new OrigWS(url, protocols) : new OrigWS(url);
      ws.addEventListener("message", function (ev) {
        try {
          if (typeof ev.data === "string") {
            emit("ws", url, ev.data);
          } else {
            const byteLen = ev.data && ev.data.byteLength ? ev.data.byteLength : 0;
            emit("ws-binary", url, "", { byteLength: byteLen });
          }
        } catch (_) {}
      });
      return ws;
    }
    WrappedWS.prototype = OrigWS.prototype;
    Object.assign(WrappedWS, OrigWS);
    window.WebSocket = WrappedWS;
  }
})();
