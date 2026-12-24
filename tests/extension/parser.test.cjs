const test = require("node:test");
const assert = require("node:assert/strict");
const {
  DEFAULT_URL_KEYWORDS,
  classifyDomStickerImage,
  explainDomStickerImage,
  extractEventsFromPayload,
  isLikelyAvatarOrUiUrl,
  makeDedupKey,
  matchesImUrl,
} = require("../../extension/parser.js");

test("matchesImUrl filters IM endpoints by keywords", () => {
  assert.ok(DEFAULT_URL_KEYWORDS.length >= 4);
  assert.equal(matchesImUrl("https://imapi.snssdk.com/v1/message/get_by_user"), true);
  assert.equal(matchesImUrl("https://www.douyin.com/aweme/v1/web/feed/"), false);
  assert.equal(matchesImUrl("https://example.invalid/custom_chat", ["custom_chat"]), true);
});

test("isLikelyAvatarOrUiUrl skips avatars and built-in icons while keeping stickers", () => {
  assert.equal(
    isLikelyAvatarOrUiUrl("https://example.douyinpic.com/aweme/100x100/aweme-avatar/mock/abc.jpeg"),
    true
  );
  assert.equal(
    isLikelyAvatarOrUiUrl("https://lf3-static.bytednsdoc.com/obj/eden-cn/emoji_small/smile.png"),
    true
  );
  assert.equal(
    isLikelyAvatarOrUiUrl("https://example.byteimg.com/tos-cn-i-im/sticker_anim.webp~tplv-noop.image"),
    false
  );
  assert.equal(
    isLikelyAvatarOrUiUrl("https://example.byteimg.com/tos-cn-i-im/emoticon_12345.webp"),
    false
  );
});

test("extractEventsFromPayload supports both peer-only and single-account includeSelfMessages modes", () => {
  const payload = {
    messages: [
      {
        server_message_id: "1001",
        sender: "u_friend",
        sender_name: "Alice",
        avatar_url: "https://example.douyinpic.com/aweme/100x100/aweme-avatar/a.jpeg",
        content: JSON.stringify({
          aweType: 5,
          url: { url_list: ["https://example.byteimg.com/tos-cn-i-123/emoticon_funny.webp"] },
        }),
      },
      {
        server_message_id: "1002",
        sender: "u_self",
        sender_name: "Me",
        is_from_me: true,
        content: JSON.stringify({
          url: { url_list: ["https://example.byteimg.com/tos-cn-i-123/self_sticker.webp"] },
        }),
      },
    ],
  };

  const peerOnly = extractEventsFromPayload(payload, new Set(["u_self"]), { includeSelfMessages: false });
  assert.equal(peerOnly.length, 1);
  assert.equal(peerOnly[0].msgId, "1001");
  assert.equal(makeDedupKey(peerOnly[0]), "msg:1001");

  const withSelf = extractEventsFromPayload(payload, new Set(["u_self"]), { includeSelfMessages: true });
  assert.equal(withSelf.length, 2);
  assert.equal(withSelf[1].msgId, "1002");
  assert.equal(withSelf[1].isSelf, true);
});

test("explainDomStickerImage respects includeSelfMessages for right-aligned stickers", () => {
  const viewport = { width: 1440, height: 900, sidebarRight: 260, headerBottom: 72 };
  const rightSelfSticker = {
    src: "https://example.byteimg.com/tos-cn-i-im/self_sent.webp",
    rect: { left: 1250, right: 1370, top: 200, bottom: 320, width: 120, height: 120 },
    borderRadius: "8px",
  };
  assert.equal(classifyDomStickerImage(rightSelfSticker, viewport, { includeSelfMessages: false }), false);
  assert.equal(classifyDomStickerImage(rightSelfSticker, viewport, { includeSelfMessages: true }), true);

  // Known Douyin IM class + biz_tag=aweme_im (sanitized mock URL)
  assert.equal(
    explainDomStickerImage(
      {
        src: "https://example.douyinpic.com/obj/tos-cn-o-0000/mockStickerAsset?lk3s=00000000&s=im_2&sc=image&biz_tag=aweme_im",
        className: "commonMyImageimgReal MessageItemEmojiimage",
        rect: { left: 185, right: 295, top: 210, bottom: 320, width: 110, height: 110 },
        borderRadius: "0px",
      },
      { width: 640, height: 800, sidebarRight: 210, headerBottom: 60 },
      { includeSelfMessages: false }
    ).ok,
    true
  );

  // Reject sidebar thumbnail
  assert.equal(
    explainDomStickerImage(
      {
        src: "https://example.byteimg.com/tos-cn-i-im/thumb.webp",
        className: "sidebar-thumb",
        rect: { left: 20, right: 100, top: 120, bottom: 200, width: 80, height: 80 },
        borderRadius: "8px",
      },
      viewport
    ).reason,
    "in-sidebar"
  );

  // Reject favorite/emoji picker overlay even with biz_tag=aweme_im
  assert.equal(
    explainDomStickerImage(
      {
        src: "https://example.douyinpic.com/obj/tos-cn-o-0000/fav?biz_tag=aweme_im",
        className: "fav_thumb",
        inPickerOrOverlay: true,
        rect: { left: 900, right: 980, top: 420, bottom: 500, width: 80, height: 80 },
        borderRadius: "0px",
      },
      viewport,
      { includeSelfMessages: true }
    ).reason,
    "in-picker-or-overlay"
  );

  // biz_tag=aweme_im does NOT bypass small/non-bubble checks when inMessageBubble is explicitly false
  assert.equal(
    explainDomStickerImage(
      {
        src: "https://example.douyinpic.com/obj/tos-cn-o-0000/fav?biz_tag=aweme_im",
        className: "obf_thumb",
        inMessageBubble: false,
        rect: { left: 900, right: 936, top: 420, bottom: 456, width: 36, height: 36 },
        borderRadius: "0px",
      },
      viewport,
      { includeSelfMessages: true }
    ).ok,
    false
  );
});
