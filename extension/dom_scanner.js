/* Pure Douyin Web DOM + React Fiber message reader.
 *
 * IMPORTANT (MV3 executeScript self-containment):
 * Both `readMessagePeers` and `collectDouyinChatFrame` are serialized via Function.toString()
 * by chrome.scripting.executeScript and MUST NOT reference any outer lexical bindings.
 */
"use strict";

(function (root) {
  async function fetchCdnImageAsBase64(imageUrl) {
    if (!imageUrl || !/^https?:\/\//i.test(imageUrl)) return null;
    try {
      const resp = await fetch(imageUrl, {
        signal: AbortSignal.timeout(6000),
        headers: {
          Accept: "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
        },
      });
      if (!resp.ok) return null;
      const buf = await resp.arrayBuffer();
      const bytes = new Uint8Array(buf);
      let binary = "";
      const chunk = 0x8000;
      for (let i = 0; i < bytes.length; i += chunk) {
        binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
      }
      const ct = resp.headers.get("content-type") || "image/webp";
      return `data:${ct};base64,${btoa(binary)}`;
    } catch (_) {
      return null;
    }
  }

  // Runs in MAIN world via chrome.scripting.executeScript.
  // Reads React Fiber props attached to rendered chat sticker <img> nodes.
  function readMessagePeers(images, includeSelfMessages) {
    const imgs = document.querySelectorAll("img");
    let components = 0;
    let models = 0;
    const pickerComponentRe =
      /(?:emoji|sticker|emoticon|gif)(?:panel|picker|popover|popup|grid|list|tab|store|favorite|collect)|(?:favorite|collect)(?:emoji|sticker|emoticon)|chatinput|inputbox|composer|toolbar/i;

    function numeric(value) {
      if (typeof value === "number" && !Number.isSafeInteger(value)) return "";
      const s = String(value ?? "");
      return /^[1-9]\d{0,23}$/.test(s) ? s : "";
    }
    function isSharedVideoMessage(m) {
      let body = m.content ?? m.msgBody;
      if (typeof body === "string") {
        if (body.length > 500000) return false;
        try {
          body = JSON.parse(
            body.replace(/("(?:aweme_id|awemeId|item_id|itemId|resource_id|resourceId)"\s*:\s*)(\d{15,22})(?=\s*[,}])/g, '$1"$2"')
          );
        } catch (_) {
          return false;
        }
      }
      for (const part of [body, body?.aweme, body?.aweme_info, body?.data, body?.share_info, m]) {
        if (!part || typeof part !== "object") continue;
        const work = numeric(part.aweme_id ?? part.awemeId ?? part.item_id ?? part.itemId ?? part.resource_id ?? part.resourceId);
        if (work.length >= 15 && work.length <= 22) return true;
        const link = String(part.share_url || part.shareUrl || part.url || "");
        if (/^https?:\/\/(?:www\.|www\.ies)?douyin\.com\/(?:share\/)?video\/(\d{15,22})(?:[/?#]|$)/.test(link)) {
          return true;
        }
      }
      return false;
    }
    function isPickerCatalogItem(m) {
      if (!m || typeof m !== "object") return false;
      const hasCatalogKeys =
        "stickerId" in m ||
        "sticker_id" in m ||
        "emoticonId" in m ||
        "emoticon_id" in m ||
        "emojiId" in m ||
        "packageId" in m ||
        "package_id" in m ||
        "animateUrl" in m ||
        "originUrl" in m;
      const hasImEnvelope =
        m.conversationId != null ||
        m.conversation_id != null ||
        m.serverId != null ||
        m.serverMessageId != null ||
        m.server_message_id != null;
      return hasCatalogKeys && !hasImEnvelope;
    }
    function parse(m) {
      if (!m || typeof m !== "object") return null;
      if (isPickerCatalogItem(m)) return { skip: true, reason: "picker-catalog-item" };
      const id = numeric(
        m.serverId ?? m.serverMessageId ?? m.server_message_id ?? m.messageId ?? m.msgId ?? m.message_id
      );
      const clientId = typeof m.clientId === "string" && m.clientId.length >= 6 ? m.clientId : "";
      const chat = String(m.conversationId ?? m.conversation_id ?? "");
      if (!chat && !id) return null;
      const hasSender =
        m.sender != null ||
        m.senderId != null ||
        m.sender_id != null ||
        m.fromUserId != null ||
        typeof m.isFromMe === "boolean" ||
        typeof m.isSelf === "boolean" ||
        typeof m.is_from_me === "boolean";
      if (!hasSender) return null;
      models++;
      const hasExplicitIsSelf =
        typeof m.isFromMe === "boolean" ||
        typeof m.isSelf === "boolean" ||
        typeof m.is_from_me === "boolean";
      const isSelf = hasExplicitIsSelf
        ? Boolean(m.isFromMe === true || m.isSelf === true || m.is_from_me === true)
        : null;
      if (isSelf === true && !includeSelfMessages) return { skip: true, reason: "self-excluded" };
      if (isSharedVideoMessage(m)) return { skip: true, isVideoCover: true };
      const sender = numeric(m.sender?.uid ?? m.sender?.id ?? m.senderId ?? m.sender_id ?? m.sender ?? m.fromUserId);
      const msgKey = id || clientId;
      if (!msgKey) return {};
      return { verified: true, sender: sender || (isSelf === true ? "self" : ""), id: msgKey, isSelf };
    }
    function inspect(el) {
      if (!el) return null;
      try {
        for (let node = el, i = 0; node && i < 6; node = node.parentElement, i++) {
          const key = Object.keys(node).find((k) => k.startsWith("__reactFiber$") || k.startsWith("__reactInternalInstance$"));
          if (!key) continue;
          components++;
          let fiber = node[key];
          for (let j = 0; fiber && j < 24; fiber = fiber.return, j++) {
            const typeName = String(fiber.type?.displayName || fiber.type?.name || "");
            if (typeName && pickerComponentRe.test(typeName)) {
              return { skip: true, reason: "picker-fiber-component" };
            }
            const p = fiber.memoizedProps;
            if (!p || typeof p !== "object") continue;
            for (const value of [p.message, p.msg, p.messageInfo, p.messageData, p.item?.message, p.data?.message, p.data, p.item, p]) {
              const result = parse(value);
              if (result) return result;
            }
          }
          break;
        }
      } catch (_) {}
      return null;
    }
    const stickers = images.map(({ index, src }) => {
      const el = imgs[index];
      return el && (el.currentSrc || el.src) === src ? inspect(el) : null;
    });
    return { stickers, components, models };
  }

  // Runs in ISOLATED world via chrome.scripting.executeScript.
  // Scans Douyin chat DOM for real chat-message stickers while strictly excluding
  // emoji/favorite picker panels, popovers, portals, input areas, and dense grids.
  function collectDouyinChatFrame(
    action,
    expectedSenderKey,
    scanOption,
    expectedArchiveScope,
    deadline,
    repairTimer,
    includeSelfMessages
  ) {
    if (deadline && Date.now() > deadline) return { opened: false, expired: true };
    if (action === "readBlob") {
      const source = expectedSenderKey;
      if (!/^blob:/i.test(source)) return null;
      return fetch(source, { signal: AbortSignal.timeout(5000) })
        .then(async (response) => {
          if (!response.ok) return null;
          const blob = await response.blob();
          return new Promise((resolve) => {
            const reader = new FileReader();
            reader.onload = () => resolve(reader.result);
            reader.onerror = () => resolve(null);
            reader.readAsDataURL(blob);
          });
        })
        .catch(() => null);
    }

    const allowSelf = Boolean(includeSelfMessages);
    const avatarRe = /aweme-avatar|user-avatar|avatar|\/100x100\/|emoji_small|static\.bytednsdoc\.com|\/(?:fav)?icons?[\/._-]|\/icon\.(?:png|svg|webp)/i;
    const vw = window.innerWidth || 1280;
    const vh = window.innerHeight || 800;
    const sidebarRight = Math.min(Math.round(vw * 0.22), 260);
    const unreadSidebarRight = Math.min(Math.round(vw * 0.55), 620);
    const chatPath = /^\/chat(?:\/|$)/.test(location.pathname);

    // Reinstall the short timer in tabs that predate an extension reload.
    if (repairTimer && chatPath && window.top === window && globalThis.__DY_CHAT_TICK__) {
      clearInterval(globalThis.__DY_CHAT_TICK__);
      delete globalThis.__DY_CHAT_TICK__;
    }
    if (chatPath && window.top === window && !globalThis.__DY_CHAT_TICK__) {
      globalThis.__DY_CHAT_TICK__ = setInterval(() => {
        if (!/^\/chat(?:\/|$)/.test(location.pathname)) return;
        try {
          chrome.runtime.sendMessage({ action: "trigger_bg_scan" }).catch(() => {});
        } catch (_) {
          clearInterval(globalThis.__DY_CHAT_TICK__);
          delete globalThis.__DY_CHAT_TICK__;
        }
      }, 4500);
    }

    const conversationSelector = "li, [role='listitem'], [role='option'], [data-conversation-id], [data-thread-id], [class*='item' i], [class*='session' i]";

    function isSidebarConversation(el) {
      if (!el) return false;
      const r = el.getBoundingClientRect();
      return (
        r.left >= 0 &&
        r.left < Math.min(310, vw * 0.32) &&
        r.right <= unreadSidebarRight &&
        r.width >= 140 &&
        r.width <= 460 &&
        r.height >= 34 &&
        r.height <= 126 &&
        r.top >= 30 &&
        r.bottom <= vh
      );
    }

    function sidebarRow(el) {
      let row = el?.closest?.(conversationSelector);
      while (row && !isSidebarConversation(row)) row = row.parentElement?.closest?.(conversationSelector);
      if (row || !chatPath) return row || null;
      for (let cur = el?.parentElement; cur && cur !== document.body; cur = cur.parentElement) {
        if (
          isSidebarConversation(cur) &&
          cur.querySelector?.("img, [class*='avatar' i]") &&
          (cur.textContent || "").trim().length > 1
        ) {
          return cur;
        }
      }
      return null;
    }

    function rowPeer(row) {
      const value = row?.getAttribute?.("data-sec-uid");
      if (value) return value;
      const peers = new Set();
      for (const link of row?.querySelectorAll?.('a[href*="/user/"]') || []) {
        const id = link.getAttribute("href")?.match(/\/user\/([^/?#]+)/)?.[1];
        if (id && id !== "self") peers.add(id);
      }
      return peers.size === 1 ? [...peers][0] : "";
    }

    let secUid = "";
    let nickname = "";
    for (const a of document.querySelectorAll('a[href*="/user/"]')) {
      const r = a.getBoundingClientRect();
      if (r.width > 0 && r.left >= sidebarRight - 30 && r.top >= 0 && r.bottom <= 110 && !sidebarRow(a)) {
        const m = (a.getAttribute("href") || "").match(/\/user\/([^/?#]+)/);
        if (m && m[1] !== "self") secUid = m[1];
        const t = (a.textContent || "").trim();
        if (t) nickname = t;
        break;
      }
    }
    if (!nickname && document.title && !/抖音/.test(document.title)) {
      nickname = document.title.trim();
    }
    if (!nickname) {
      for (const el of document.querySelectorAll("span, div, h1, h2, h3")) {
        if (el.children.length > 0) continue;
        const r = el.getBoundingClientRect();
        if (r.width > 0 && r.height > 10 && r.left >= sidebarRight && r.top >= 4 && r.bottom <= 80) {
          const t = (el.textContent || "").trim();
          if (t && t.length <= 40 && !/^(搜索|私信|消息|关闭)$/.test(t)) {
            nickname = t;
            break;
          }
        }
      }
    }

    const selectedRow = [
      ...document.querySelectorAll(
        "[aria-selected='true'], [aria-current='true'], [data-selected='true'], [class*='conversation' i][class*='active' i], [class*='item' i][class*='selected' i]"
      ),
    ]
      .map(sidebarRow)
      .find(Boolean);
    const selectedSecUid = rowPeer(selectedRow);
    const conversationId =
      selectedRow?.getAttribute("data-conversation-id") || selectedRow?.getAttribute("data-thread-id") || "";
    const senderKey = secUid || selectedSecUid || conversationId || nickname || "chat";
    const senderNickname = nickname || "抖音私信";

    const retryAfter = (globalThis.__DY_RETRY_AFTER__ ??= new WeakMap());
    const excluded = /^(系统通知|互动消息|粉丝通知|抖音小助手)(?:\s|[:：]|$)/;
    let markerCount = 0;

    function rowLines(row) {
      return String(row.innerText || row.textContent || "")
        .split(/[\r\n]+/)
        .map((s) => s.trim())
        .filter(Boolean);
    }

    function findUnreadConversation() {
      const visible = [];
      for (const el of document.querySelectorAll(
        "[class*='unread'], [class*='Unread'], [class*='badge'], [class*='Badge'], [data-unread-count], [aria-label*='未读'], span, div, i, sup"
      )) {
        const attrCount = el.getAttribute("data-unread-count");
        const label = el.getAttribute("aria-label") || "";
        if (attrCount !== null && !/^[1-9]\d*\+?$/.test(attrCount.trim())) continue;
        const r = el.getBoundingClientRect();
        if (!r.width || !r.height || r.left < 0 || r.right > unreadSidebarRight || r.top < 30 || r.bottom > vh) continue;
        if (el.children.length > 0 && attrCount === null && !label.includes("未读") && (r.width > 40 || r.height > 28)) continue;
        const count = (el.textContent || "").trim();
        const labeled = /未读/.test(label) && !/(?:^|\D)0\s*条未读/.test(label);
        const numbered = /^(?:[1-9]\d{0,2})\+?$/.test(count);
        const dot = !count && r.width <= 16 && r.height <= 16;
        const unreadClass = /unread/i.test(String(el.className || ""));
        const explicit = attrCount !== null || labeled || (unreadClass && (numbered || dot));
        if (!explicit && ((!numbered && !dot) || r.width > 40 || r.height > 28)) continue;
        const style = window.getComputedStyle?.(el);
        if (style?.visibility === "hidden" || style?.opacity === "0") continue;
        if (!explicit) {
          const rgb = style?.backgroundColor?.match(/rgba?\(\s*(\d+)[ ,]+(\d+)[ ,]+(\d+)(?:,\s*([\d.]+))?/i);
          if (!rgb || Number(rgb[1]) < 190 || Number(rgb[1]) - Number(rgb[2]) < 100 || Number(rgb[3]) > 175 || Number(rgb[4]) === 0) continue;
        }
        markerCount++;
        const item = sidebarRow(el) || sidebarRow(el.parentElement);
        if (!item || item === selectedRow) continue;
        const lines = rowLines(item);
        if (excluded.test(lines[0] || "")) continue;
        if (!visible.includes(item)) visible.push(item);
      }
      visible.sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
      return visible.find((row) => (retryAfter.get(row) || 0) <= Date.now()) || null;
    }

    function conversationTarget(row) {
      if (!document.elementFromPoint) return { element: row };
      const r = row.getBoundingClientRect();
      for (const [x, y] of [[0.48, 0.45], [0.56, 0.68], [0.42, 0.3]]) {
        const clientX = Math.round(r.left + r.width * x);
        const clientY = Math.round(r.top + r.height * y);
        const element = document.elementFromPoint(clientX, clientY);
        if (!element || !row.contains(element) || typeof element.click !== "function") continue;
        if (element.closest?.("a[href], button, input, textarea, [contenteditable=true], [role=menuitem], [role=dialog]")) continue;
        return { element, clientX, clientY };
      }
      return null;
    }

    function clickConversation({ element, clientX, clientY }) {
      if (typeof MouseEvent === "undefined" || clientX === undefined) return element.click();
      const options = { view: window, bubbles: true, cancelable: true, composed: true, clientX, clientY, button: 0, detail: 1 };
      for (const down of [true, false]) {
        const type = down ? "down" : "up";
        options.buttons = down ? 1 : 0;
        if (typeof PointerEvent !== "undefined") {
          element.dispatchEvent(new PointerEvent("pointer" + type, { ...options, pointerType: "mouse", isPrimary: true }));
        }
        element.dispatchEvent(new MouseEvent("mouse" + type, options));
      }
      if (element.isConnected !== false) element.dispatchEvent(new MouseEvent("click", options));
    }

    // ── Defense-in-depth helpers to isolate real chat bubbles from emoji/favorite pickers ──
    const BLOCKED_ROLES = new Set([
      "dialog",
      "alertdialog",
      "listbox",
      "menu",
      "menubar",
      "tabpanel",
      "tablist",
      "tooltip",
      "combobox",
    ]);
    // Carefully avoids real chat bubble classes (MessageItemEmojiimage / commonMyImageimgReal /
    // emoji-wrap / tooltip-trigger) while blocking all emoji/favorite panels, popovers, portals & inputs.
    const PICKER_OR_OVERLAY_RE =
      /(?:emoji|sticker|emoticon|gif)[-_ ]?(?:panel|picker|palette|list|grid|popover|popup|modal|tab|bar|selector|menu|store|shop|fav|favorite|collect|recommend|search)|(?:favorite|collect)[-_ ]?(?:emoji|sticker|emoticon|panel|list|grid|tab)|(?:semi-popover|semi-portal|semi-tooltip-wrapper|semi-dropdown|semi-modal|arco-trigger-popup|arco-popover|arco-dropdown|arco-modal)|(?:^|[^a-z])(?:popover|popup|tooltip|picker|portal|dropdown|contextmenu)(?![-_]?(?:trigger|target|anchor|ref|reference|host))(?:[^a-z]|$)|(?:^|[^a-z])(?:chat[-_]?input|im[-_]?input|msg[-_]?input|input[-_]?box|input[-_]?area|input[-_]?bar|input[-_]?panel|msg[-_]?editor|chat[-_]?editor|composer|toolbar)(?:[^a-z]|$)/i;
    const PICKER_LABEL_RE = /表情面板|收藏表情|选择表情|常用表情|搜索表情|推荐表情|表情选择|自定义表情/;
    const MESSAGE_IMG_RE = /MessageItemEmojiimage|commonMyImageimgReal|MessageItem.*Image/i;
    const MESSAGE_CONTAINER_RE =
      /(?:MessageItem(?![-_]?List)|message[-_]item|msg[-_]item|message[-_]row|msg[-_]row|message[-_]bubble|msg[-_]bubble|MessageContent|message[-_]content|messageCard|im[-_]message(?![-_]?(?:list|panel|container|wrap|box|area|view|scroll))|chat[-_]message(?![-_]?(?:list|panel|container|wrap|box|area|view|scroll)))/i;

    // Locate the visible chat composer top Y so anything inside/below the input bar is excluded
    let chatInputTop = Infinity;
    for (const inp of document.querySelectorAll("textarea, [contenteditable='true']")) {
      const ist = window.getComputedStyle?.(inp);
      if (ist && (ist.display === "none" || ist.visibility === "hidden")) continue;
      const ir = inp.getBoundingClientRect?.();
      if (ir && ir.width >= 120 && ir.height >= 16 && ir.left >= sidebarRight - 40 && ir.top > vh * 0.45) {
        if (ir.top < chatInputTop) chatInputTop = ir.top;
      }
    }

    function hasMessageAttr(el) {
      return Boolean(el?.getAttribute?.("data-message-id") || el?.getAttribute?.("data-msg-id"));
    }

    function isRealMessageNode(el) {
      if (!el) return false;
      if (hasMessageAttr(el)) return true;
      const c = typeof el.className === "string" ? el.className : "";
      return MESSAGE_CONTAINER_RE.test(c);
    }

    function analyzeCandidateDom(img, r) {
      const imgCls = typeof img.className === "string" ? img.className : "";
      let hasMessageAncestor = hasMessageAttr(img);
      let hasMessageDomProof = MESSAGE_IMG_RE.test(imgCls) || hasMessageAncestor;
      let scrollContainerRect = null;

      if (chatInputTop < Infinity && r.top >= chatInputTop - 6) {
        return { blocked: "below-input-bar", hasMessageDomProof: false, scrollContainerRect: null };
      }

      if (img.closest?.("textarea, input, [contenteditable='true']")) {
        return { blocked: "in-input-control", hasMessageDomProof: false, scrollContainerRect: null };
      }

      let cur = img.parentElement;
      for (let depth = 0; cur && cur !== document.body && cur !== document.documentElement && depth < 14; depth++, cur = cur.parentElement) {
        const cls = typeof cur.className === "string" ? cur.className : "";
        const idStr = typeof cur.id === "string" ? cur.id : "";
        const role = String(cur.getAttribute?.("role") || "").toLowerCase();
        const ariaModal = cur.getAttribute?.("aria-modal");
        const ariaLabel = String(cur.getAttribute?.("aria-label") || cur.getAttribute?.("title") || "");
        const dataHints = [
          cur.getAttribute?.("data-e2e"),
          cur.getAttribute?.("data-testid"),
          cur.getAttribute?.("data-type"),
        ]
          .filter(Boolean)
          .join(" ");

        if (BLOCKED_ROLES.has(role) || ariaModal === "true") {
          return { blocked: `role:${role || "modal"}`, hasMessageDomProof: false, scrollContainerRect: null };
        }
        const combinedMeta = `${cls} ${idStr} ${dataHints}`;
        if (PICKER_OR_OVERLAY_RE.test(combinedMeta)) {
          return { blocked: "picker-or-overlay-class", hasMessageDomProof: false, scrollContainerRect: null };
        }
        if (ariaLabel && PICKER_LABEL_RE.test(ariaLabel)) {
          return { blocked: "picker-aria-label", hasMessageDomProof: false, scrollContainerRect: null };
        }

        if (depth < 8 && isRealMessageNode(cur)) {
          hasMessageAncestor = true;
          hasMessageDomProof = true;
        }

        const cr = cur.getBoundingClientRect?.();
        const st = window.getComputedStyle?.(cur);

        if (st && cr) {
          const isFloatingBox = cr.width > 0 && cr.height > 0 && (cr.width < vw * 0.88 || cr.height < vh * 0.88);
          if (st.position === "fixed" && isFloatingBox && !hasMessageAncestor) {
            return { blocked: "fixed-floating-overlay", hasMessageDomProof: false, scrollContainerRect: null };
          }
          const zVal = Number.parseInt(st.zIndex, 10);
          if (
            (st.position === "absolute" || st.position === "sticky") &&
            Number.isFinite(zVal) &&
            zVal >= 10 &&
            !hasMessageAncestor &&
            cr.width >= 150 &&
            cr.width < vw * 0.82 &&
            cr.height >= 100 &&
            cr.height < vh * 0.82
          ) {
            return { blocked: "zindex-popover", hasMessageDomProof: false, scrollContainerRect: null };
          }
        }

        // Reject if a compact ancestor panel wraps an input/editor box
        if (
          !hasMessageAncestor &&
          cr &&
          cr.height > 0 &&
          cr.height < vh * 0.65 &&
          cur.querySelector?.("textarea, input, [contenteditable='true']")
        ) {
          return { blocked: "in-input-container", hasMessageDomProof: false, scrollContainerRect: null };
        }

        // Dense horizontal thumbnail grid detector (catches obfuscated CSS-module favorite/emoji panels,
        // even if picker thumbnails reuse a shared <img> class such as commonMyImageimgReal):
        // Real IM chat messages stack vertically (<= 2 images on a row: avatar + sticker), whereas
        // sticker pickers lay out >= 3 thumbnails side-by-side on the same horizontal row.
        if (
          !hasMessageAncestor &&
          depth >= 1 &&
          depth <= 6 &&
          cr &&
          cr.width >= 160 &&
          cr.width <= Math.min(760, vw * 0.85) &&
          cr.height >= 80 &&
          typeof cur.querySelectorAll === "function"
        ) {
          const panelImgs = cur.querySelectorAll("img");
          if (panelImgs.length >= 3) {
            let sameRowCount = 0;
            const seenCols = [];
            for (const other of panelImgs) {
              const or = other.getBoundingClientRect?.();
              if (!or || or.width < 20 || or.height < 20 || or.width > 180 || or.height > 180) continue;
              if (Math.abs(or.top - r.top) <= 20) {
                const cx = Math.round((or.left + or.right) / 2);
                if (!seenCols.some((x) => Math.abs(x - cx) < 16)) {
                  seenCols.push(cx);
                  sameRowCount++;
                }
              }
            }
            if (sameRowCount >= 3) {
              return { blocked: `dense-grid:${sameRowCount}cols/${panelImgs.length}imgs`, hasMessageDomProof: false, scrollContainerRect: null };
            }
          }
        }

        if (!scrollContainerRect && cr && cr.width >= 240 && cr.height >= 180) {
          if (/MessageList|message|chat|scroll/i.test(cls) || st?.overflowY === "auto" || st?.overflowY === "scroll") {
            scrollContainerRect = cr;
          }
        }
      }

      return { blocked: "", hasMessageDomProof, scrollContainerRect };
    }

    const allImgs = Array.from(document.querySelectorAll("img"));
    const stickers = [];
    const rejected = [];

    for (const img of allImgs) {
      const src = img.currentSrc || img.src || "";
      const cls = typeof img.className === "string" ? img.className : "";
      const r = img.getBoundingClientRect();
      if (!src || !/^(https?:\/\/|blob:)/i.test(src)) continue;
      if (avatarRe.test(src)) continue;
      if (img.closest?.('a[href*="/video/"]')) continue;
      if (/(?:^|[?&/_=-])(?:video_)?cover(?:[?&/_=.-]|$)/i.test(src) || /video.*cover|aweme.*cover/i.test(cls)) continue;
      if (sidebarRow(img)) continue;

      const domInfo = analyzeCandidateDom(img, r);
      if (domInfo.blocked) {
        rejected.push(domInfo.blocked);
        continue;
      }

      const messageEl = img.closest?.("[data-message-id], [data-msg-id]");
      const domMsgId = messageEl?.getAttribute?.("data-message-id") || messageEl?.getAttribute?.("data-msg-id") || "";
      const hasMessageDomProof = domInfo.hasMessageDomProof || Boolean(domMsgId);
      const isKnownImClass = MESSAGE_IMG_RE.test(cls);

      if (hasMessageDomProof || isKnownImClass) {
        if (r.width < 20 || r.height < 20) {
          rejected.push(`${Math.round(r.width)}x${Math.round(r.height)} too-small`);
          continue;
        }
        const cr = domInfo.scrollContainerRect;
        const centerX = (r.left + r.right) / 2;
        const isRightSide = cr && cr.width > 120 ? centerX - cr.left > cr.width * 0.68 : centerX > vw * 0.78;
        if (isRightSide && !allowSelf) {
          rejected.push("self-right");
          continue;
        }
        stickers.push({
          src,
          cls,
          index: allImgs.indexOf(img),
          id: domMsgId,
          isSelfSide: isRightSide,
          hasMessageDomProof: true,
        });
      } else if (chatPath) {
        // Fallback candidate when DOM classes are obfuscated: MUST be verified by React Fiber in scanner.js
        const br = window.getComputedStyle?.(img)?.borderRadius || "";
        if (
          r.width >= 48 &&
          r.height >= 48 &&
          r.left >= sidebarRight &&
          r.bottom > 70 &&
          !(br.includes("50%") && r.width <= 60)
        ) {
          const centerX = (r.left + r.right) / 2;
          const isRightSide = centerX > sidebarRight + (vw - sidebarRight) * 0.62;
          if (!isRightSide || allowSelf) {
            stickers.push({
              src,
              cls,
              index: allImgs.indexOf(img),
              id: domMsgId,
              isSelfSide: isRightSide,
              hasMessageDomProof: false,
            });
          }
        }
      }
    }

    const bodyText = document.body ? document.body.innerText || "" : "";
    const hasLoginModal = /扫码登录|验证码登录|请完成安全验证/.test(bodyText);
    const polling = (scanOption === true || action === "openUnread") && chatPath && !hasLoginModal;
    const unread = polling ? findUnreadConversation() : null;
    const signature = JSON.stringify(stickers.map(({ src, id }) => [id, src.split("?")[0]]));

    if (action === "openUnread") {
      if (!unread || senderKey !== expectedSenderKey || signature !== scanOption) {
        return { opened: false };
      }
      const target = conversationTarget(unread);
      if (!target) {
        retryAfter.set(unread, Date.now() + 8000);
        return { opened: false, blocked: true };
      }
      retryAfter.set(unread, Date.now() + 15000);
      clickConversation(target);
      return { opened: true };
    }

    return {
      href: location.href,
      pathname: location.pathname,
      online: !hasLoginModal,
      senderKey,
      senderNickname,
      conversationId,
      canOpenUnread: Boolean(polling && unread),
      markerCount,
      signature,
      totalImgs: allImgs.length,
      stickers,
      rejected: rejected.slice(0, 8),
    };
  }

  const api = {
    fetchCdnImageAsBase64,
    readMessagePeers,
    collectDouyinChatFrame,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.__DY_DOM_SCANNER__ = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this);
