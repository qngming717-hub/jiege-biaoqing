const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const domScannerSrc = fs.readFileSync(path.join(__dirname, "../../extension/dom_scanner.js"), "utf8");
const scannerSrc = fs.readFileSync(path.join(__dirname, "../../extension/scanner.js"), "utf8");

function createHarness(initialStorage = {}, options = {}) {
  const storage = structuredClone(initialStorage);
  const posted = [];
  const tabs = options.tabs || [{ id: 1, url: "https://www.douyin.com/chat", active: true }];
  const styleMap = new WeakMap();

  function matchesSimpleSelector(el, sel) {
    if (!el || !sel) return false;
    const tag = String(el.tagName || "").toLowerCase();
    for (const rawPart of sel.split(",")) {
      const part = rawPart.trim();
      if (!part) continue;
      if (part === "img" && tag === "img") return true;
      if (part === "textarea" && tag === "textarea") return true;
      if (part === "input" && tag === "input") return true;
      if (part === "[contenteditable='true']" || part === "[contenteditable=true]") {
        if (el.getAttribute?.("contenteditable") === "true") return true;
      }
      if (part === "[data-message-id]" && el.getAttribute?.("data-message-id")) return true;
      if (part === "[data-msg-id]" && el.getAttribute?.("data-msg-id")) return true;
      if (part === 'a[href*="/video/"]' && tag === "a" && String(el.getAttribute?.("href") || "").includes("/video/")) {
        return true;
      }
      if (part === 'a[href*="/user/"]' && tag === "a" && String(el.getAttribute?.("href") || "").includes("/user/")) {
        return true;
      }
    }
    return false;
  }

  function walkTree(node, out) {
    if (!node) return;
    out.push(node);
    for (const ch of node.children || []) {
      walkTree(ch, out);
    }
  }

  function makeEl({
    tag = "div",
    className = "",
    id = "",
    attrs = {},
    rect = { left: 0, right: 1280, top: 0, bottom: 800, width: 1280, height: 800 },
    style = {},
    textContent = "",
    children = [],
    fiber = null,
    src = "",
  } = {}) {
    const el = {
      tagName: tag.toUpperCase(),
      className,
      id,
      src,
      currentSrc: src,
      textContent,
      innerText: textContent,
      children: [],
      parentElement: null,
      getBoundingClientRect: () => ({ ...rect }),
      getAttribute: (k) => (Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null),
      closest(sel) {
        let cur = this;
        while (cur) {
          if (matchesSimpleSelector(cur, sel)) return cur;
          cur = cur.parentElement;
        }
        return null;
      },
      querySelectorAll(sel) {
        const all = [];
        for (const ch of this.children) walkTree(ch, all);
        return all.filter((n) => matchesSimpleSelector(n, sel));
      },
      querySelector(sel) {
        return this.querySelectorAll(sel)[0] || null;
      },
      appendChild(child) {
        child.parentElement = this;
        this.children.push(child);
        return child;
      },
    };
    if (fiber) el.__reactFiber$mock = fiber;
    styleMap.set(el, {
      borderRadius: "0px",
      overflowY: "visible",
      position: "static",
      zIndex: "auto",
      display: "block",
      visibility: "visible",
      ...style,
    });
    for (const ch of children) el.appendChild(ch);
    return el;
  }

  function makeImg(
    src,
    {
      left = 320,
      top = 200,
      width = 120,
      height = width,
      cls = "MessageItemEmojiimage",
      msgId = "",
      fiber = null,
      style = {},
      attrs = {},
    } = {}
  ) {
    const imgAttrs = { ...attrs };
    if (msgId && !imgAttrs["data-message-id"]) imgAttrs["data-message-id"] = msgId;
    return makeEl({
      tag: "img",
      src,
      className: cls,
      attrs: imgAttrs,
      rect: { left, right: left + width, top, bottom: top + height, width, height },
      style,
      fiber,
    });
  }

  const rootBody = makeEl({
    tag: "body",
    rect: { left: 0, right: 1280, top: 0, bottom: 800, width: 1280, height: 800 },
  });

  if (typeof options.buildDom === "function") {
    options.buildDom({ rootBody, makeEl, makeImg });
  } else {
    const list = makeEl({
      className: "MessageList_scroll",
      rect: { left: 280, right: 1280, top: 64, bottom: 660, width: 1000, height: 596 },
      style: { overflowY: "auto" },
    });
    const imgs = options.images || [
      makeImg("https://example.douyinpic.com/peer.webp", { left: 320, msgId: "101" }),
      makeImg("https://example.douyinpic.com/self.webp", { left: 1120, msgId: "102" }),
    ];
    for (const img of imgs) list.appendChild(img);
    rootBody.appendChild(list);
  }

  const pageDoc = {
    title: options.title || "抖音私信",
    body: rootBody,
    documentElement: rootBody,
    querySelectorAll: (sel) => rootBody.querySelectorAll(sel),
  };

  const pageSandbox = {
    window: {
      innerWidth: 1280,
      innerHeight: 800,
      getComputedStyle: (el) =>
        styleMap.get(el) || {
          borderRadius: "0px",
          overflowY: "visible",
          position: "static",
          zIndex: "auto",
          display: "block",
          visibility: "visible",
        },
    },
    document: pageDoc,
    location: { href: "https://www.douyin.com/chat", pathname: "/chat" },
    Date,
    WeakMap,
    Set,
    Map,
    JSON,
    Math,
    Array,
    Object,
    String,
    Number,
    Boolean,
    RegExp,
    setInterval: () => 1,
    clearInterval: () => {},
    chrome: { runtime: { sendMessage: () => Promise.resolve() } },
  };
  pageSandbox.globalThis = pageSandbox;

  const chrome = {
    runtime: { getManifest: () => ({ version: "2.0.0" }) },
    tabs: { query: async () => tabs },
    storage: {
      local: {
        get: (keys, cb) => cb(structuredClone(storage)),
        set: (obj, cb) => {
          Object.assign(storage, structuredClone(obj));
          if (cb) cb();
        },
      },
    },
    scripting: {
      executeScript: async ({ func, args }) => {
        const runner = vm.runInNewContext(`(${func.toString()})`, pageSandbox);
        const result = await runner(...(args || []));
        return [{ frameId: 0, result }];
      },
    },
  };

  const fetchImpl = async (url, init) => {
    if (url.startsWith("https://example.douyinpic.com/")) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "image/webp" },
        arrayBuffer: async () => Uint8Array.from([82, 73, 70, 70]).buffer,
      };
    }
    if (url.endsWith("/api/pairing/exchange")) {
      const body = JSON.parse(init.body);
      if (body.code === "654321") {
        return {
          ok: true,
          status: 200,
          json: async () => ({ ok: true, api_token: "tok_paired_123", backend_url: "http://127.0.0.1:8765" }),
        };
      }
      return { ok: false, status: 400, json: async () => ({ detail: "配对码错误" }) };
    }
    posted.push({ url, headers: init.headers, body: JSON.parse(init.body) });
    return {
      ok: true,
      status: 200,
      text: async () => JSON.stringify({ ok: true, created: true, sticker_id: posted.length }),
    };
  };

  const ctx = vm.createContext({
    chrome,
    fetch: fetchImpl,
    AbortSignal: { timeout: () => undefined },
    btoa: (s) => Buffer.from(s, "binary").toString("base64"),
    Date,
    Set,
    Map,
    Object,
    Array,
    String,
    Number,
    Boolean,
    JSON,
    Uint8Array,
    Promise,
    Error,
    setTimeout,
    clearTimeout,
    console,
  });
  ctx.globalThis = ctx;
  vm.runInContext(domScannerSrc, ctx);
  vm.runInContext(scannerSrc, ctx);
  return { scanner: ctx.__DY_SCANNER__, storage, posted, makeImg };
}

test("unpaired extension refuses to upload and pairs cleanly via 6-digit code", async () => {
  const h = createHarness({});
  const before = await h.scanner.scanAllDouyinTabs(false);
  assert.equal(before.ok, false);
  assert.equal(before.unpaired, true);
  assert.equal(h.posted.length, 0);

  const badPair = await h.scanner.pairWithCode("000000");
  assert.equal(badPair.ok, false);

  const okPair = await h.scanner.pairWithCode("654321");
  assert.equal(okPair.ok, true);
  assert.equal(h.storage.apiToken, "tok_paired_123");
  assert.equal(h.storage.backendUrl, "http://127.0.0.1:8765");
});

test("single-account includeSelfMessages=true captures both peer and self-sent stickers without binding codes", async () => {
  const h = createHarness({ apiToken: "tok_ok", includeSelfMessages: true });
  const res = await h.scanner.scanAllDouyinTabs(false);
  assert.equal(res.ok, true);
  assert.equal(res.ingestedNow, 2);

  const stickers = h.posted.filter((p) => p.url.endsWith("/api/ingest/sticker"));
  assert.equal(stickers.length, 2);
  assert.equal(stickers[0].headers["X-API-Token"], "tok_ok");
  assert.ok(stickers[1].body.sender_label.includes("我发出"));

  // Second scan deduplicates both stickers completely
  const res2 = await h.scanner.scanAllDouyinTabs(false);
  assert.equal(res2.ingestedNow, 0);
});

test("dual-account includeSelfMessages=false skips right-aligned self-sent stickers", async () => {
  const h = createHarness({ apiToken: "tok_ok", includeSelfMessages: false });
  const res = await h.scanner.scanAllDouyinTabs(false);
  assert.equal(res.ok, true);
  assert.equal(res.ingestedNow, 1);

  const stickers = h.posted.filter((p) => p.url.endsWith("/api/ingest/sticker"));
  assert.equal(stickers.length, 1);
  assert.equal(stickers[0].body.image_url, "https://example.douyinpic.com/peer.webp");
});

function buildChatWithFavoritePickerPanels({ rootBody, makeEl, makeImg }) {
  // Chat header showing peer name "测试好友"
  rootBody.appendChild(
    makeEl({
      tag: "a",
      attrs: { href: "/user/MS4wLjAB_mock_peer" },
      rect: { left: 310, right: 420, top: 18, bottom: 48, width: 110, height: 30 },
      textContent: "测试好友",
    })
  );

  // Real chat message timeline
  const msgList = makeEl({
    className: "MessageList_main",
    rect: { left: 280, right: 1280, top: 64, bottom: 650, width: 1000, height: 586 },
    style: { overflowY: "auto" },
  });
  const peerMsg = makeEl({
    className: "semi-tooltip-trigger MessageItem_peer",
    attrs: { "data-message-id": "2001" },
    rect: { left: 300, right: 520, top: 150, bottom: 290, width: 220, height: 140 },
    children: [
      makeImg("https://example.douyinpic.com/peer_real.webp?biz_tag=aweme_im", {
        left: 340,
        top: 160,
        width: 120,
        cls: "commonMyImageimgReal MessageItemEmojiimage",
      }),
    ],
  });
  const selfMsg = makeEl({
    className: "MessageItem_self",
    attrs: { "data-message-id": "2002" },
    rect: { left: 1020, right: 1240, top: 310, bottom: 450, width: 220, height: 140 },
    children: [
      makeImg("https://example.douyinpic.com/self_real.webp?biz_tag=aweme_im", {
        left: 1080,
        top: 320,
        width: 120,
        cls: "commonMyImageimgReal MessageItemEmojiimage",
      }),
    ],
  });
  msgList.appendChild(peerMsg);
  msgList.appendChild(selfMsg);
  rootBody.appendChild(msgList);

  // Chat input bar at bottom (y=670)
  const composer = makeEl({
    className: "chat-input-box",
    rect: { left: 280, right: 1280, top: 668, bottom: 780, width: 1000, height: 112 },
    children: [
      makeEl({
        tag: "textarea",
        rect: { left: 300, right: 1180, top: 678, bottom: 740, width: 880, height: 62 },
      }),
      makeImg("https://example.douyinpic.com/input_preview.webp?biz_tag=aweme_im", {
        left: 1040,
        top: 682,
        width: 72,
        cls: "preview_thumb",
      }),
    ],
  });
  rootBody.appendChild(composer);

  // Variant C1: Popover / emoji-panel classes floating above right side of input
  const popoverPanel = makeEl({
    className: "semi-portal",
    rect: { left: 760, right: 1240, top: 320, bottom: 650, width: 480, height: 330 },
    children: [
      makeEl({
        className: "semi-popover favorite-emoji-panel",
        rect: { left: 760, right: 1240, top: 320, bottom: 650, width: 480, height: 330 },
        children: Array.from({ length: 6 }, (_, i) =>
          makeImg(`https://example.douyinpic.com/fav_popover_${i}.webp?biz_tag=aweme_im`, {
            left: 780 + (i % 3) * 84,
            top: 340 + Math.floor(i / 3) * 84,
            width: 72,
            cls: "fav_img",
          })
        ),
      }),
    ],
  });
  rootBody.appendChild(popoverPanel);

  // Variant C2: role="dialog" + position: fixed floating overlay
  const dialogPanel = makeEl({
    className: "hash_overlay_9a",
    attrs: { role: "dialog" },
    rect: { left: 780, right: 1220, top: 340, bottom: 640, width: 440, height: 300 },
    style: { position: "fixed", zIndex: "1050" },
    children: Array.from({ length: 4 }, (_, i) =>
      makeImg(`https://example.douyinpic.com/fav_dialog_${i}.webp?biz_tag=aweme_im`, {
        left: 800 + (i % 2) * 90,
        top: 360 + Math.floor(i / 2) * 90,
        width: 76,
        cls: "d_img",
      })
    ),
  });
  rootBody.appendChild(dialogPanel);

  // Variant C3: Obfuscated CSS-module 5x3 dense thumbnail grid (no role, no fixed, no semantic class;
  // even reuses shared `commonMyImageimgReal` class on thumbnails!)
  const denseGridPanel = makeEl({
    className: "x9a2_wrap",
    rect: { left: 760, right: 1210, top: 330, bottom: 630, width: 450, height: 300 },
    children: [
      makeEl({
        className: "k3m1_inner",
        rect: { left: 770, right: 1200, top: 340, bottom: 620, width: 430, height: 280 },
        children: Array.from({ length: 15 }, (_, i) =>
          makeImg(`https://example.douyinpic.com/fav_grid_${i}.webp?biz_tag=aweme_im`, {
            left: 780 + (i % 5) * 80,
            top: 350 + Math.floor(i / 5) * 82,
            width: 68,
            cls: i % 2 === 0 ? "commonMyImageimgReal" : "cell_hash_12",
          })
        ),
      }),
    ],
  });
  rootBody.appendChild(denseGridPanel);

  // Variant C4: Absolute-positioned z-index popover reusing commonMyImageimgReal (no semantic class, no dense grid)
  const zPopoverPanel = makeEl({
    className: "m8z_float",
    rect: { left: 840, right: 1180, top: 380, bottom: 610, width: 340, height: 230 },
    style: { position: "absolute", zIndex: "1030" },
    children: [
      makeImg("https://example.douyinpic.com/fav_zpop_1.webp?biz_tag=aweme_im", {
        left: 900,
        top: 400,
        width: 72,
        cls: "commonMyImageimgReal",
      }),
    ],
  });
  rootBody.appendChild(zPopoverPanel);

  // Variant C5: Minimal 2-item obfuscated panel (not dense grid, no role, no fixed, no message bubble/Fiber)
  const sparseObfuscatedPanel = makeEl({
    className: "z7q_holder",
    rect: { left: 860, right: 1180, top: 400, bottom: 610, width: 320, height: 210 },
    children: [
      makeImg("https://example.douyinpic.com/fav_sparse_1.webp?biz_tag=aweme_im", {
        left: 900,
        top: 410,
        width: 72,
        cls: "obf_thumb",
      }),
      makeImg("https://example.douyinpic.com/fav_sparse_2.webp?biz_tag=aweme_im", {
        left: 900,
        top: 500,
        width: 72,
        cls: "obf_thumb",
      }),
    ],
  });
  rootBody.appendChild(sparseObfuscatedPanel);
}

test("favorite/emoji picker panels above chat input yield ZERO false captures while keeping real peer & self stickers", async () => {
  const h = createHarness(
    { apiToken: "tok_ok", includeSelfMessages: true },
    { buildDom: buildChatWithFavoritePickerPanels }
  );
  const res = await h.scanner.scanAllDouyinTabs(false);
  assert.equal(res.ok, true);
  assert.equal(res.stickersFound, 2);
  assert.equal(res.ingestedNow, 2);

  const stickers = h.posted.filter((p) => p.url.endsWith("/api/ingest/sticker"));
  assert.equal(stickers.length, 2);
  assert.equal(stickers[0].body.image_url, "https://example.douyinpic.com/peer_real.webp?biz_tag=aweme_im");
  assert.equal(stickers[0].body.sender_label, "测试好友");
  assert.equal(stickers[1].body.image_url, "https://example.douyinpic.com/self_real.webp?biz_tag=aweme_im");
  assert.equal(stickers[1].body.sender_label, "测试好友 (我发出)");
});

test("includeSelfMessages=false excludes both self-sent chat bubbles and all favorite picker panels", async () => {
  const h = createHarness(
    { apiToken: "tok_ok", includeSelfMessages: false },
    { buildDom: buildChatWithFavoritePickerPanels }
  );
  const res = await h.scanner.scanAllDouyinTabs(false);
  assert.equal(res.ok, true);
  assert.equal(res.stickersFound, 1);
  assert.equal(res.ingestedNow, 1);

  const stickers = h.posted.filter((p) => p.url.endsWith("/api/ingest/sticker"));
  assert.equal(stickers.length, 1);
  assert.equal(stickers[0].body.image_url, "https://example.douyinpic.com/peer_real.webp?biz_tag=aweme_im");
  assert.equal(stickers[0].body.sender_label, "测试好友");
});

test("React Fiber verifies obfuscated real chat messages while blocking picker components and catalog models", async () => {
  const h = createHarness(
    { apiToken: "tok_ok", includeSelfMessages: true },
    {
      buildDom: ({ rootBody, makeEl, makeImg }) => {
        const list = makeEl({
          className: "obf_scroll_list",
          rect: { left: 280, right: 1280, top: 64, bottom: 650, width: 1000, height: 586 },
          style: { overflowY: "auto" },
        });
        // Real incoming message with obfuscated DOM + valid IM React Fiber
        list.appendChild(
          makeImg("https://example.douyinpic.com/fiber_peer.webp", {
            left: 340,
            top: 140,
            width: 110,
            cls: "obf_img_a",
            fiber: {
              type: { name: "ChatStickerBubble" },
              memoizedProps: {
                message: {
                  serverId: "9001",
                  conversationId: "0:1:100:200",
                  sender: "200",
                  isFromMe: false,
                },
              },
            },
          })
        );
        // Real self message with obfuscated DOM + valid IM React Fiber (isFromMe=true)
        list.appendChild(
          makeImg("https://example.douyinpic.com/fiber_self.webp", {
            left: 1080,
            top: 280,
            width: 110,
            cls: "obf_img_b",
            fiber: {
              type: { name: "ChatStickerBubble" },
              memoizedProps: {
                message: {
                  serverId: "9002",
                  conversationId: "0:1:100:200",
                  sender: "100",
                  isFromMe: true,
                },
              },
            },
          })
        );
        // Obfuscated picker item carrying sticker catalog props (no serverId/conversationId) -> REJECT
        list.appendChild(
          makeImg("https://example.douyinpic.com/picker_catalog.webp?biz_tag=aweme_im", {
            left: 980,
            top: 430,
            width: 80,
            cls: "obf_img_c",
            fiber: {
              type: { name: "ThumbCard" },
              memoizedProps: {
                item: {
                  stickerId: "88881",
                  packageId: "12",
                  animateUrl: "https://example.douyinpic.com/picker_catalog.webp",
                },
              },
            },
          })
        );
        // Obfuscated picker item inside a FavoriteEmojiPanel Fiber component -> REJECT
        list.appendChild(
          makeImg("https://example.douyinpic.com/picker_component.webp?biz_tag=aweme_im", {
            left: 980,
            top: 530,
            width: 80,
            cls: "obf_img_d",
            fiber: {
              type: { displayName: "FavoriteEmojiPanel" },
              memoizedProps: {
                message: {
                  serverId: "9999",
                  conversationId: "0:1:100:200",
                  sender: "100",
                  isFromMe: true,
                },
              },
            },
          })
        );
        rootBody.appendChild(list);
      },
    }
  );

  const res = await h.scanner.scanAllDouyinTabs(false);
  assert.equal(res.ok, true);
  assert.equal(res.stickersFound, 2);
  assert.equal(res.ingestedNow, 2);

  const stickers = h.posted.filter((p) => p.url.endsWith("/api/ingest/sticker"));
  assert.deepEqual(
    stickers.map((s) => s.body.image_url),
    [
      "https://example.douyinpic.com/fiber_peer.webp",
      "https://example.douyinpic.com/fiber_self.webp",
    ]
  );
  assert.ok(!stickers[0].body.sender_label.includes("我发出"));
  assert.ok(stickers[1].body.sender_label.includes("我发出"));
});

test("MV3 executeScript self-containment: injected dom_scanner functions run cleanly in isolated vm context", () => {
  const dom = require("../../extension/dom_scanner.js");
  const minimalSandbox = {
    window: { innerWidth: 1280, innerHeight: 800, getComputedStyle: () => ({}) },
    document: {
      title: "抖音私信",
      body: { innerText: "" },
      documentElement: {},
      querySelectorAll: () => [],
    },
    location: { href: "https://www.douyin.com/chat", pathname: "/chat" },
    Date,
    WeakMap,
    Set,
    Map,
    JSON,
    Math,
    Array,
    Object,
    String,
    Number,
    Boolean,
    RegExp,
    setInterval: () => 1,
    clearInterval: () => {},
    chrome: { runtime: { sendMessage: () => Promise.resolve() } },
  };
  minimalSandbox.globalThis = minimalSandbox;

  const collectFn = vm.runInNewContext(`(${dom.collectDouyinChatFrame.toString()})`, minimalSandbox);
  const frameRes = collectFn("collect", null, false, "", Date.now() + 5000, false, true);
  assert.equal(frameRes.pathname, "/chat");
  assert.equal(frameRes.stickers.length, 0);

  const readPeersFn = vm.runInNewContext(`(${dom.readMessagePeers.toString()})`, minimalSandbox);
  const peerRes = readPeersFn([], true);
  assert.equal(peerRes.stickers.length, 0);
});
