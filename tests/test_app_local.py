from __future__ import annotations

import base64
import io
import logging
import time
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from backend.app import create_app, redact_wall_key_query
from backend.config import PRESET_COMPAT_BYTES, PRESET_HD_BYTES, Settings, discover_ffmpeg_path

FFMPEG_BIN = discover_ffmpeg_path("ffmpeg")


def _png_bytes(color=(30, 180, 120, 255), size=(160, 160)) -> bytes:
    img = Image.new("RGBA", size, color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _anim_gif_bytes() -> bytes:
    f1 = Image.new("RGB", (80, 80), (255, 0, 0))
    f2 = Image.new("RGB", (80, 80), (0, 255, 0))
    buf = io.BytesIO()
    f1.save(buf, format="GIF", save_all=True, append_images=[f2], duration=80, loop=0)
    return buf.getvalue()


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        host="0.0.0.0",
        port=8765,
        data_dir=tmp_path / "data",
        ffmpeg_path=FFMPEG_BIN,
        host_lan_ip="192.168.1.10",
        base_dir=tmp_path,
    )


def test_auto_generated_secrets_and_localhost_console_isolation(tmp_path: Path):
    settings = _make_settings(tmp_path)
    app = create_app(settings)

    assert len(settings.ingest_api_token) >= 24
    assert len(settings.wall_access_key) >= 18
    assert "change-me" not in settings.ingest_api_token
    assert (settings.data_dir / ".local-secrets.json").is_file()

    # Non-loopback LAN client cannot access desktop console or pairing endpoints
    with TestClient(app, client=("192.168.1.88", 50000)) as lan_client:
        assert lan_client.get("/console").status_code == 403
        assert lan_client.get("/api/console/state").status_code == 403
        assert lan_client.post("/api/pairing/create").status_code == 403
        assert lan_client.post("/api/pairing/exchange", json={"code": "123456"}).status_code == 403
        assert lan_client.get("/wall").status_code == 401
        assert lan_client.get("/wall/api/stickers").status_code == 401

    # Loopback client can access console and health
    with TestClient(app, client=("127.0.0.1", 50001)) as local_client:
        health = local_client.get("/health").json()
        assert health["mode"] == "local"
        assert health["max_output_bytes"] == PRESET_COMPAT_BYTES
        assert "本地控制台" in local_client.get("/console").text
        state = local_client.get("/api/console/state").json()
        assert state["settings"]["max_output_bytes"] == PRESET_COMPAT_BYTES
        assert state["network"]["active_ip"] == "192.168.1.10"


def test_pairing_exchange_ingest_dedup_and_wall_as_gif_flow(tmp_path: Path):
    settings = _make_settings(tmp_path)
    app = create_app(settings)

    with TestClient(app, client=("127.0.0.1", 51000)) as local:
        # 1. Create 6-digit pairing code and exchange once
        pair = local.post("/api/pairing/create").json()
        code = pair["code"]
        assert len(code) == 6 and code.isdigit()
        assert local.post("/api/pairing/exchange", json={"code": "000000"}).status_code == 400
        exchanged = local.post("/api/pairing/exchange", json={"code": code})
        assert exchanged.status_code == 200
        api_token = exchanged.json()["api_token"]
        assert api_token == settings.ingest_api_token
        # Single-use code cannot be replayed
        assert local.post("/api/pairing/exchange", json={"code": code}).status_code == 400

        # 2. Switch quality preset 1 MiB <-> 2.5 MiB
        r_hd = local.post("/api/console/settings", json={"max_output_bytes": PRESET_HD_BYTES})
        assert r_hd.status_code == 200 and r_hd.json()["max_output_bytes"] == PRESET_HD_BYTES
        r_compat = local.post("/api/console/settings", json={"max_output_bytes": PRESET_COMPAT_BYTES})
        assert r_compat.status_code == 200 and r_compat.json()["max_output_bytes"] == PRESET_COMPAT_BYTES

        # 3. Extension ingests static PNG + animated GIF, with msg_id dedup
        headers = {"X-API-Token": api_token}
        assert local.post("/api/ingest/sticker", json={"image_base64": ""}).status_code == 401

        png_b64 = base64.b64encode(_png_bytes()).decode()
        gif_b64 = base64.b64encode(_anim_gif_bytes()).decode()

        r1 = local.post(
            "/api/ingest/sticker",
            headers=headers,
            json={"douyin_msg_id": "dm:chat1:101", "sender_label": "好友A (我发出)", "image_base64": png_b64},
        ).json()
        assert r1["created"] is True
        r1_dup = local.post(
            "/api/ingest/sticker",
            headers=headers,
            json={"douyin_msg_id": "dm:chat1:101", "sender_label": "好友A (我发出)", "image_base64": png_b64},
        ).json()
        assert r1_dup["created"] is False

        r2 = local.post(
            "/api/ingest/sticker",
            headers=headers,
            json={"douyin_msg_id": "dm:chat1:102", "sender_label": "好友A", "image_base64": gif_b64},
        ).json()
        assert r2["created"] is True

        sid_static, sid_anim = r1["sticker_id"], r2["sticker_id"]
        for _ in range(60):
            s1 = app.state.db.get_sticker(sid_static)
            s2 = app.state.db.get_sticker(sid_anim)
            if s1["status"] == "ready" and s2["status"] == "ready":
                break
            time.sleep(0.05)
        assert s1["status"] == "ready" and s1["file_name"] == f"stk_{sid_static}.png"
        assert s2["status"] == "ready" and s2["file_name"] == f"stk_{sid_anim}.gif"

        # 4. Offline SVG QR generation
        qr = local.get("/api/console/qr.svg")
        assert qr.status_code == 200
        assert qr.headers["content-type"] == "image/svg+xml"
        assert b"<svg" in qr.content

        # 5. Control queue: console triggers scan -> extension polls & acks
        local.post("/api/console/scan")
        cmd = local.post("/api/control", headers=headers, json={"unread": False, "include_self": True}).json()["command"]
        assert cmd["op"] == "scan"
        assert local.post("/api/control", headers=headers, json={"ack": cmd["id"], "ok": True}).json()["command"] is None

        # 6. Export ZIP with static_as_gif=1 converts static sticker to GIF inside archive
        z_res = local.get("/api/export-zip?filter=uncollected&static_as_gif=1")
        assert z_res.status_code == 200
        with zipfile.ZipFile(io.BytesIO(z_res.content)) as zf:
            names = sorted(zf.namelist())
            assert len(names) == 2
            assert all(name.endswith(".gif") for name in names)
            for name in names:
                assert zf.read(name).startswith(b"GIF")

    # 7. Phone on LAN scans QR (?k=<wall_access_key>), gets cookie, fetches wall & ?as_gif=1, marks collected
    with TestClient(app, client=("192.168.1.99", 52000)) as phone:
        scan = phone.get(f"/wall?k={settings.wall_access_key}", follow_redirects=False)
        assert scan.status_code == 302 and scan.headers["location"] == "/wall"
        assert scan.headers.get("cache-control") == "private, no-store"
        assert scan.headers.get("referrer-policy") == "no-referrer"
        assert "l1_wall_key=" in scan.headers.get("set-cookie", "")

        # Follow cookie-authenticated wall
        wall_html = phone.get("/wall")
        assert wall_html.status_code == 200 and "静图转 GIF" in wall_html.text

        uncol = phone.get("/wall/api/stickers?collected=uncollected").json()
        assert len(uncol["items"]) == 2
        by_id = {it["id"]: it for it in uncol["items"]}
        assert by_id[sid_static]["gif_url"] == f"/wall/media/{sid_static}/sticker.gif"
        assert by_id[sid_anim]["gif_url"] == f"/wall/media/{sid_anim}/sticker.gif"
        assert by_id[sid_static]["media_url"] == f"/wall/media/{sid_static}"
        assert by_id[sid_anim]["media_url"] == f"/wall/media/{sid_anim}"

        # Static sticker served as original PNG (wall.html staticAsGif=false -> item.media_url)
        orig_png = phone.get(by_id[sid_static]["media_url"])
        assert orig_png.status_code == 200
        assert orig_png.headers["content-type"] == "image/png"
        assert orig_png.headers.get("cache-control") == "private, max-age=600"
        assert orig_png.content.startswith(b"\x89PNG\r\n\x1a\n")

        # Primary slash .gif route used by wall.html & console.html (staticAsGif=true -> item.gif_url)
        as_gif_slash = phone.get(by_id[sid_static]["gif_url"])
        assert as_gif_slash.status_code == 200
        assert as_gif_slash.headers["content-type"] == "image/gif"
        assert as_gif_slash.headers.get("cache-control") == "private, max-age=600"
        assert f'filename="sticker_{sid_static}.gif"' in as_gif_slash.headers.get("content-disposition", "")
        assert as_gif_slash.content.startswith(b"GIF89a")
        with Image.open(io.BytesIO(as_gif_slash.content)) as im:
            assert getattr(im, "n_frames", 1) == 2

        # Primary slash .gif route for native animated sticker (wall.html -> item.gif_url)
        anim_slash = phone.get(by_id[sid_anim]["gif_url"])
        assert anim_slash.status_code == 200
        assert anim_slash.headers["content-type"] == "image/gif"
        assert anim_slash.headers.get("cache-control") == "private, max-age=600"
        assert f'filename="sticker_{sid_anim}.gif"' in anim_slash.headers.get("content-disposition", "")
        assert anim_slash.content.startswith(b"GIF")

        # Backwards-compatible .gif and ?as_gif=1 routes all remain 200 and identical
        as_gif_dot = phone.get(f"/wall/media/{sid_static}.gif?as_gif=1")
        assert as_gif_dot.status_code == 200
        assert as_gif_dot.headers["content-type"] == "image/gif"
        assert f'filename="sticker_{sid_static}.gif"' in as_gif_dot.headers.get("content-disposition", "")
        assert as_gif_dot.content == as_gif_slash.content

        as_gif_compat = phone.get(f"/wall/media/{sid_static}?as_gif=1")
        assert as_gif_compat.status_code == 200
        assert as_gif_compat.headers["content-type"] == "image/gif"
        assert f'filename="sticker_{sid_static}.gif"' in as_gif_compat.headers.get("content-disposition", "")
        assert as_gif_compat.content == as_gif_slash.content

        anim_dot = phone.get(f"/wall/media/{sid_anim}.gif")
        assert anim_dot.status_code == 200
        assert anim_dot.headers["content-type"] == "image/gif"
        assert anim_dot.content == anim_slash.content

        # Versioned cache written on disk in data/gif_cache/v2_stk_{id}.gif
        assert (settings.data_dir / "gif_cache" / f"v2_stk_{sid_static}.gif").is_file()

        # Thumbnail works with ETag
        thumb = phone.get(f"/wall/thumb/{sid_anim}")
        assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/png"
        assert phone.get(f"/wall/thumb/{sid_anim}", headers={"If-None-Match": thumb.headers["etag"]}).status_code == 304

        # Mark static sticker as collected
        col_resp = phone.post(f"/wall/api/stickers/{sid_static}/collect", json={"collected": True}).json()
        assert col_resp["sticker"]["collected"] is True
        assert col_resp["stats"]["uncollected"] == 1
        assert col_resp["stats"]["collected"] == 1

    # 8. Resetting wall key invalidates old phone cookie immediately
    with TestClient(app, client=("127.0.0.1", 51002)) as local:
        old_key = settings.wall_access_key
        local.post("/api/console/settings", json={"reset_wall_key": True})
        assert settings.wall_access_key != old_key
    with TestClient(app, client=("192.168.1.99", 52001)) as phone2:
        assert phone2.get(f"/wall?k={old_key}").status_code == 401


def test_wall_key_access_log_redaction():
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        0,
        "%s %s %s %s %s",
        ("192.168.1.99", "GET", "/wall?k=super-secret-key", "1.1", 302),
        None,
    )
    assert redact_wall_key_query(record) is True
    assert "super-secret-key" not in record.getMessage()
    assert "/wall" in record.getMessage()


def test_wall_and_console_media_routes_have_no_conflict_and_graceful_fallback(tmp_path: Path):
    settings = _make_settings(tmp_path)
    app = create_app(settings)

    with TestClient(app, client=("127.0.0.1", 53000)) as local:
        # OpenAPI schema compiles cleanly with int path converters
        assert local.get("/openapi.json").status_code == 200

        # Upload static PNG and animated GIF via console
        r_png = local.post(
            "/api/console/upload",
            files={"file": ("static.png", _png_bytes(), "image/png")},
        )
        assert r_png.status_code == 200
        s_png = r_png.json()["sticker"]

        r_gif = local.post(
            "/api/console/upload",
            files={"file": ("anim.gif", _anim_gif_bytes(), "image/gif")},
        )
        assert r_gif.status_code == 200
        s_gif = r_gif.json()["sticker"]

        # Exactly simulate wall.html & console.html image src resolution across all 4 modes
        for item, use_as_gif, expected_ct, expected_magic in [
            (s_gif, True, "image/gif", b"GIF"),
            (s_gif, False, "image/gif", b"GIF"),
            (s_png, True, "image/gif", b"GIF89a"),
            (s_png, False, "image/png", b"\x89PNG"),
        ]:
            src = (
                item["gif_url"] or item["media_url"]
                if item["is_animated"]
                else (item["gif_url"] or f"{item['media_url']}?as_gif=1" if use_as_gif else item["media_url"])
            )
            resp = local.get(src)
            assert resp.status_code == 200, f"GET {src} failed: {resp.status_code} {resp.text}"
            assert resp.headers["content-type"] == expected_ct
            assert resp.content.startswith(expected_magic)

        # Templates never forge an unadvertised /wall/media/${id}.gif fallback
        wall_text = local.get("/wall").text
        console_text = local.get("/console").text
        assert "/wall/media/${item.id}.gif" not in wall_text
        assert "/wall/media/${currentPreviewItem.id}.gif" not in console_text
        assert "img.onerror" in wall_text
