/* Douyin IM payload & DOM sticker classifier. */
(function (root) {
  "use strict";

  const DEFAULT_URL_KEYWORDS = [
    "/im/",
    "imapi",
    "message",
    "conversation",
    "pull",
    "get_messages",
    "msg",
  ];

  const AVATAR_OR_UI_PATTERNS = [
    /aweme-avatar/i,
    /user-avatar/i,
    /avatar/i,
    /\/100x100\//i,
    /emoji_small/i,
    /static\.bytednsdoc\.com/i,
    /\/(?:fav)?icons?[\/._-]/i,
    /\/icon\.(?:png|svg|webp)/i,
  ];

  const IMAGE_URL_HINT =
    /^https?:\/\/[^\s"'<>]+(\.(webp|gif|png|jpe?g)|byteimg\.com|douyinpic\.com|snssdk\.com|tos-cn-i-|tplv-)/i;

  function matchesImUrl(url, keywords) {
    if (!url || typeof url !== "string") return false;
    const list = Array.isArray(keywords) && keywords.length ? keywords : DEFAULT_URL_KEYWORDS;
    const lower = url.toLowerCase();
    return list.some((kw) => kw && lower.includes(String(kw).toLowerCase()));
  }

  function isLikelyAvatarOrUiUrl(url) {
    if (!url || typeof url !== "string") return true;
    return AVATAR_OR_UI_PATTERNS.some((re) => re.test(url));
  }

  function tryParseJson(val) {
    if (typeof val !== "string") return null;
    const trimmed = val.trim();
    if (!trimmed.startsWith("{") && !trimmed.startsWith("[")) return null;
    try {
      return JSON.parse(trimmed);
    } catch (_) {
      return null;
    }
  }

  function collectImageUrlsFromContent(obj, out, visited) {
    if (!obj || typeof obj !== "object") return;
    if (visited.has(obj)) return;
    visited.add(obj);

    if (Array.isArray(obj)) {
      for (const item of obj) {
        if (typeof item === "string" && IMAGE_URL_HINT.test(item) && !isLikelyAvatarOrUiUrl(item)) {
          out.push(item);
        } else if (item && typeof item === "object") {
          collectImageUrlsFromContent(item, out, visited);
        }
      }
      return;
    }

    for (const [k, v] of Object.entries(obj)) {
      if (/avatar|head|icon|cover_thumb/i.test(k)) continue;
      if (typeof v === "string") {
        if (IMAGE_URL_HINT.test(v) && !isLikelyAvatarOrUiUrl(v)) {
          out.push(v);
        } else {
          const parsed = tryParseJson(v);
          if (parsed) collectImageUrlsFromContent(parsed, out, visited);
        }
      } else if (v && typeof v === "object") {
        collectImageUrlsFromContent(v, out, visited);
      }
    }
  }

  function looksLikeMessageRecord(obj) {
    if (!obj || typeof obj !== "object" || Array.isArray(obj)) return false;
    const hasSender =
      "sender" in obj ||
      "sender_id" in obj ||
      "sender_sec_uid" in obj ||
      "from_user_id" in obj ||
      "sec_sender" in obj;
    const hasContent = "content" in obj || "msg_body" in obj || "text" in obj;
    return hasSender && hasContent;
  }

  function extractEventsFromPayload(payload, selfUserIds, options) {
    const includeSelf = Boolean(options && options.includeSelfMessages);
    const selfSet = selfUserIds instanceof Set ? selfUserIds : new Set(selfUserIds || []);
    const events = [];
    const seenObjects = new WeakSet();

    function walk(node) {
      if (!node || typeof node !== "object") return;
      if (seenObjects.has(node)) return;
      seenObjects.add(node);

      if (Array.isArray(node)) {
        for (const item of node) walk(item);
        return;
      }

      if (looksLikeMessageRecord(node)) {
        const senderCandidates = [
          node.sender_sec_uid,
          node.sec_sender,
          node.sender,
          node.sender_id,
          node.from_user_id,
        ]
          .filter((v) => v !== undefined && v !== null && String(v).trim() !== "")
          .map((v) => String(v).trim());
        const senderKey = senderCandidates[0] || "";
        const isSelfMessage =
          node.is_self === true ||
          node.is_from_me === true ||
          senderCandidates.some((id) => selfSet.has(id));
        if (senderKey && (includeSelf || !isSelfMessage)) {
          const senderNickname = String(
            node.sender_name || node.sender_nickname || node.nickname || senderKey
          ).trim();
          const msgIdRaw =
            node.server_message_id || node.msg_id || node.message_id || node.id || null;
          const msgId = msgIdRaw !== null && msgIdRaw !== undefined ? String(msgIdRaw) : null;

          const rawContent = node.content !== undefined ? node.content : node.msg_body;
          const parsedContent =
            typeof rawContent === "string" ? tryParseJson(rawContent) : rawContent;

          const urls = [];
          if (parsedContent && typeof parsedContent === "object") {
            collectImageUrlsFromContent(parsedContent, urls, new WeakSet());
          }
          if (urls.length > 0) {
            events.push({
              kind: "sticker",
              msgId,
              senderKey,
              senderNickname,
              imageUrl: urls[0],
              isSelf: isSelfMessage,
            });
          }
        }
        return;
      }

      for (const value of Object.values(node)) {
        if (typeof value === "string") {
          const parsed = tryParseJson(value);
          if (parsed) walk(parsed);
        } else if (value && typeof value === "object") {
          walk(value);
        }
      }
    }

    walk(payload);
    return events;
  }

  function makeDedupKey(evt) {
    if (evt && evt.msgId) return `msg:${evt.msgId}`;
    if (evt && evt.kind === "sticker" && evt.imageUrl) {
      const cleanUrl = evt.imageUrl.split("?")[0];
      return `stk:${evt.senderKey}:${cleanUrl}`;
    }
    return `evt:${evt ? evt.senderKey : ""}`;
  }

  function explainDomStickerImage(info, viewport, options) {
    const includeSelf = Boolean(options && options.includeSelfMessages);
    if (!info || !info.src || !info.rect || !viewport) {
      return { ok: false, reason: "missing-info" };
    }
    if (info.inPickerOrOverlay) {
      return { ok: false, reason: "in-picker-or-overlay" };
    }
    if (!/^(https?:\/\/|blob:)/i.test(info.src)) {
      return { ok: false, reason: "unsupported-scheme" };
    }
    if (isLikelyAvatarOrUiUrl(info.src)) {
      return { ok: false, reason: "avatar-or-ui-url" };
    }

    const r = info.rect;
    const cls = String(info.className || "");
    const isKnownImClass = /MessageItemEmojiimage|commonMyImageimgReal|MessageItem.*Image/i.test(cls);
    const hasMessageContainer = Boolean(info.inMessageBubble || isKnownImClass);
    const isKnownImSticker = hasMessageContainer || (/biz_tag=aweme_im/i.test(info.src) && info.inMessageBubble !== false);

    if (isKnownImSticker) {
      if (r.width < 20 || r.height < 20) {
        return { ok: false, reason: `too-small:${Math.round(r.width)}x${Math.round(r.height)}` };
      }
      if (!includeSelf) {
        if (info.containerRect && info.containerRect.width > 120) {
          const cr = info.containerRect;
          const relCenter = (r.left + r.right) / 2 - cr.left;
          if (relCenter > cr.width * 0.65) {
            return { ok: false, reason: "right-aligned-self" };
          }
        } else {
          const centerX = (r.left + r.right) / 2;
          if (viewport.width && centerX > viewport.width * 0.78) {
            return { ok: false, reason: "right-aligned-self" };
          }
        }
      }
      return { ok: true, reason: "ok-im-class" };
    }

    if (r.width < 48 || r.height < 48) {
      return { ok: false, reason: `too-small:${Math.round(r.width)}x${Math.round(r.height)}` };
    }
    const br = String(info.borderRadius || "");
    if ((br.includes("50%") || br.includes("999")) && Math.max(r.width, r.height) <= 58) {
      return { ok: false, reason: "round-avatar" };
    }

    const sidebarRight = Number(viewport.sidebarRight || 210);
    const headerBottom = Number(viewport.headerBottom || 60);
    if (r.left < sidebarRight) {
      return { ok: false, reason: "in-sidebar" };
    }
    if (r.bottom <= headerBottom + 10) {
      return { ok: false, reason: "above-header" };
    }
    if (viewport.height && r.top > viewport.height - 50) {
      return { ok: false, reason: "below-chat" };
    }

    if (!includeSelf) {
      const chatWidth = Math.max(1, viewport.width - sidebarRight);
      const centerX = (r.left + r.right) / 2;
      if (centerX > sidebarRight + chatWidth * 0.62) {
        return { ok: false, reason: "right-aligned-self" };
      }
    }

    return { ok: true, reason: "ok" };
  }

  function classifyDomStickerImage(info, viewport, options) {
    return explainDomStickerImage(info, viewport, options).ok;
  }

  const api = {
    DEFAULT_URL_KEYWORDS,
    matchesImUrl,
    isLikelyAvatarOrUiUrl,
    extractEventsFromPayload,
    makeDedupKey,
    explainDomStickerImage,
    classifyDomStickerImage,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.__DY_PARSER__ = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this);
