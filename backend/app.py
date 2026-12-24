"""Zone 2 (Local-First): FastAPI application for L1 pure local edition."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import logging
import secrets
import threading
import time
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from backend.config import PRESET_COMPAT_BYTES, PRESET_HD_BYTES, Settings, save_local_secrets
from backend.core.converter import ConversionError, check_ffmpeg_available, convert_sticker
from backend.core.thumbnails import PRIVATE_HEADERS, thumbnail_response
from backend.core.worker import StickerWorker
from backend.local.db import LocalDatabase
from backend.local.desktop import build_stickers_zip, open_media_folder, reveal_media_file
from backend.local.network import discover_lan_network, is_valid_ipv4
from backend.local.pairing import PairingManager
from backend.local.qr import generate_qr_svg

logger = logging.getLogger(__name__)
TEMPLATES_DIR = Path(__file__).parent / "templates"
WALL_COOKIE_NAME = "l1_wall_key"
MEDIA_TYPES = {
    ".gif": "image/gif",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
ALLOWED_CONTROL_OPS = {"scan", "reload", "unread_on", "unread_off"}


class StickerIngestPayload(BaseModel):
    douyin_msg_id: Optional[str] = None
    sender_label: str = ""
    douyin_nickname: str = ""
    source_type: str = "dm"
    image_base64: Optional[str] = None
    image_url: Optional[str] = None


class HeartbeatPayload(BaseModel):
    online: bool
    captured_count: int = 0
    detail: str = ""


class CollectPayload(BaseModel):
    collected: bool


class ConsoleSettingsPayload(BaseModel):
    max_output_bytes: Optional[int] = Field(default=None, ge=65_536, le=10 * 1024 * 1024)
    selected_lan_ip: Optional[str] = None
    custom_lan_ip: Optional[str] = None
    reset_wall_key: bool = False


class PairingExchangePayload(BaseModel):
    code: str = Field(max_length=32)


class ControlPollPayload(BaseModel):
    ack: int = Field(default=0, ge=0, le=2**31 - 1)
    ok: bool = False
    unread: bool = False
    include_self: bool = True


class _ControlQueue:
    """Lightweight in-memory single-user command queue for desktop -> extension controls."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seq = 0
        self._pending: Optional[Dict[str, Any]] = None
        self._last_poll_at: float = 0.0
        self._last_state: Dict[str, Any] = {}

    def enqueue(self, op: str) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            self._seq += 1
            cmd = {"id": self._seq, "op": op, "state": "queued", "created_at": now}
            self._pending = cmd
            return dict(cmd)

    def poll(self, payload: ControlPollPayload) -> Optional[Dict[str, Any]]:
        now = time.time()
        with self._lock:
            self._last_poll_at = now
            self._last_state = {
                "unread": payload.unread,
                "include_self": payload.include_self,
                "updated_at": now,
            }
            if payload.ack and self._pending and self._pending["id"] == payload.ack:
                self._pending["state"] = "done" if payload.ok else "failed"
                return None
            if self._pending and self._pending["state"] == "queued":
                if now - self._pending["created_at"] <= 90:
                    self._pending["state"] = "running"
                    return {"id": self._pending["id"], "op": self._pending["op"]}
                self._pending["state"] = "timeout"
            return None

    def snapshot(self) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            live = bool(self._last_poll_at and (now - self._last_poll_at) < 90)
            return {
                "live": live,
                "updated_at": self._last_poll_at or None,
                "state": dict(self._last_state),
                "last_command": dict(self._pending) if self._pending else None,
            }


def redact_wall_key_query(record: logging.LogRecord) -> bool:
    """Strip ?k=... from Uvicorn access logs so wall keys never leak to stdout/files."""
    args = record.args
    if isinstance(args, tuple) and len(args) == 5:
        target = str(args[2])
        if target.startswith("/wall") and "k=" in target:
            record.args = (*args[:2], target.split("?", 1)[0], *args[3:])
    return True


def _is_loopback(request: Request) -> bool:
    host = request.client.host if request.client else ""
    return host in ("127.0.0.1", "::1", "localhost")


def _render_locked_wall_page() -> HTMLResponse:
    html = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>请扫码打开本地表情墙</title>
  <style>
    body { margin: 0; min-height: 100vh; display: grid; place-items: center; background: #f3f7f5;
      color: #16241c; font: 15px/1.6 system-ui, -apple-system, sans-serif; padding: 20px; }
    main { max-width: 400px; background: #fff; border: 1px solid #d9e4dd; border-radius: 16px;
      padding: 24px; text-align: center; box-shadow: 0 8px 24px rgba(15, 23, 42, .06); }
    h1 { font-size: 20px; margin: 0 0 10px; }
    p { margin: 0 0 8px; color: #475569; }
    .tip { margin-top: 14px; padding: 10px 12px; border-radius: 10px; background: #eff8f1;
      color: #14532d; font-size: 13px; }
  </style>
</head>
<body>
  <main>
    <h1>需要扫码访问表情墙</h1>
    <p>当前链接缺少或已失效的局域网访问密钥。</p>
    <div class="tip">请在电脑打开本地控制台，使用手机微信重新扫描二维码进入。</div>
  </main>
</body>
</html>"""
    return HTMLResponse(html, status_code=401, headers=PRIVATE_HEADERS)


def create_app(settings: Settings) -> FastAPI:
    settings.ensure_secrets()
    db = LocalDatabase(settings.data_dir / "stickers.db")
    pairing = PairingManager(ttl_seconds=300)
    control_queue = _ControlQueue()
    # Snapshot templates at startup so HTML/JS always matches this running server's routes.
    console_html = (TEMPLATES_DIR / "console.html").read_text(encoding="utf-8")
    wall_html = (TEMPLATES_DIR / "wall.html").read_text(encoding="utf-8")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        db.init()
        worker = StickerWorker(settings=settings, db=db)
        worker.start()

        ffmpeg_ok, ffmpeg_info = check_ffmpeg_available(settings.ffmpeg_path)
        app.state.settings = settings
        app.state.db = db
        app.state.worker = worker
        app.state.pairing = pairing
        app.state.control = control_queue
        app.state.ffmpeg_ok = ffmpeg_ok
        app.state.ffmpeg_info = ffmpeg_info
        try:
            yield
        finally:
            await worker.stop()
            db.close()

    app = FastAPI(title="Douyin-to-WeChat Sticker Local", version="1.0.0", lifespan=lifespan)

    def require_api_token(x_api_token: Optional[str] = Header(default=None)) -> None:
        if not x_api_token or not hmac.compare_digest(x_api_token, settings.ingest_api_token):
            raise HTTPException(status_code=401, detail="Invalid X-API-Token")

    def require_local_console(request: Request) -> None:
        if settings.allow_remote_console:
            return
        if not _is_loopback(request):
            raise HTTPException(status_code=403, detail="控制台仅允许在电脑本机访问 (127.0.0.1)")

    def _has_valid_wall_key(request: Request, k: Optional[str] = None) -> bool:
        expected = settings.wall_access_key
        if not expected:
            return False
        candidate = k if k is not None else request.query_params.get("k")
        if candidate and hmac.compare_digest(candidate, expected):
            return True
        cookie_val = request.cookies.get(WALL_COOKIE_NAME)
        if cookie_val and hmac.compare_digest(cookie_val, expected):
            return True
        return False

    def require_wall_or_local(request: Request) -> None:
        if _is_loopback(request) or _has_valid_wall_key(request):
            return
        raise HTTPException(status_code=401, detail="未授权访问，请使用手机微信扫描电脑控制台二维码")

    def _network_state() -> Dict[str, Any]:
        info = discover_lan_network(
            port=settings.port,
            env_host_ip=settings.host_lan_ip,
            env_candidates=settings.host_lan_candidates,
            selected_ip=db.get_meta("selected_lan_ip"),
            custom_ip=db.get_meta("custom_lan_ip"),
        )
        active_ip = str(info.get("active_ip") or "")
        wall_base = f"http://{active_ip}:{settings.port}/wall" if active_ip else ""
        wall_qr_url = (
            f"{wall_base}?k={quote(settings.wall_access_key, safe='')}" if wall_base else ""
        )
        info["wall_base_url"] = wall_base
        info["wall_qr_url"] = wall_qr_url
        info["custom_lan_ip"] = db.get_meta("custom_lan_ip")
        return info

    def _serialize_sticker(row: Dict[str, Any]) -> Dict[str, Any]:
        file_name = row.get("file_name") or ""
        has_file = bool(file_name and app.state.worker.resolve_media_path(file_name) is not None)
        sid = row["id"]
        return {
            "id": sid,
            "source_type": row["source_type"],
            "sender_label": row["sender_label"] or ("本地上传" if row["source_type"] == "upload" else "抖音私信"),
            "is_animated": bool(row["is_animated"]),
            "orig_format": row["orig_format"],
            "orig_size_bytes": row["orig_size_bytes"],
            "file_name": file_name if has_file else "",
            "output_format": row["output_format"],
            "output_size_bytes": row["output_size_bytes"],
            "tier_used": row["tier_used"],
            "status": row["status"],
            "error_msg": row["error_msg"],
            "collected": row["collected_at"] is not None,
            "collected_at": row["collected_at"],
            "created_at": row["created_at"],
            "thumb_url": f"/wall/thumb/{sid}" if has_file else "",
            "media_url": f"/wall/media/{sid}" if has_file else "",
            "gif_url": f"/wall/media/{sid}/sticker.gif" if has_file else "",
        }

    # ── Health & Entry ────────────────────────────────────────────────────

    @app.get("/health")
    async def health() -> dict:
        return {
            "ok": True,
            "mode": "local",
            "version": "1.0.0",
            "ffmpeg_ok": app.state.ffmpeg_ok,
            "ffmpeg_info": app.state.ffmpeg_info,
            "max_output_bytes": app.state.worker.effective_max_output_bytes(),
            "heartbeat": db.get_heartbeat(),
        }

    @app.get("/")
    async def root_redirect(request: Request):
        if _is_loopback(request) or settings.allow_remote_console:
            return RedirectResponse(url="/console", status_code=302)
        return RedirectResponse(url="/wall", status_code=302)

    # ── Extension Ingest / Heartbeat / Control ────────────────────────────

    @app.post("/api/ingest/sticker", dependencies=[Depends(require_api_token)])
    async def ingest_sticker(payload: StickerIngestPayload) -> dict:
        raw_bytes: Optional[bytes] = None
        if payload.image_base64:
            b64_str = payload.image_base64
            if "," in b64_str and b64_str.startswith("data:"):
                b64_str = b64_str.split(",", 1)[1]
            try:
                raw_bytes = base64.b64decode(b64_str, validate=True)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid image_base64: {exc}") from exc
        elif not payload.image_url:
            raise HTTPException(status_code=400, detail="image_base64 or image_url required")

        sha = (
            hashlib.sha256(raw_bytes).hexdigest()
            if raw_bytes is not None
            else hashlib.sha256((payload.image_url or "").encode("utf-8")).hexdigest()
        )
        sender_label = (payload.sender_label or payload.douyin_nickname or "").strip()
        source_type = payload.source_type if payload.source_type in {"dm", "upload", "comment"} else "dm"

        sticker_id, created = db.insert_sticker(
            douyin_msg_id=payload.douyin_msg_id,
            source_sha256=sha,
            source_type=source_type,
            sender_label=sender_label,
            dedup_recent_sha_seconds=30.0 if raw_bytes is not None else 0.0,
        )
        if created:
            app.state.worker.enqueue(
                sticker_id, raw_bytes=raw_bytes, image_url=payload.image_url
            )
        return {"ok": True, "sticker_id": sticker_id, "created": created}

    @app.post("/api/heartbeat", dependencies=[Depends(require_api_token)])
    async def heartbeat(payload: HeartbeatPayload) -> dict:
        hb = db.upsert_heartbeat(
            online=payload.online,
            captured_count=payload.captured_count,
            detail=payload.detail,
        )
        return {"ok": True, "heartbeat": hb}

    @app.post("/api/control", dependencies=[Depends(require_api_token)])
    async def control_poll(request: Request, payload: ControlPollPayload) -> dict:
        if not _is_loopback(request):
            raise HTTPException(status_code=403, detail="Local extension only")
        cmd = control_queue.poll(payload)
        return {"ok": True, "command": cmd}

    # ── Extension One-Click Pairing (localhost only) ──────────────────────

    @app.post("/api/pairing/create", dependencies=[Depends(require_local_console)])
    async def create_pairing_code() -> dict:
        info = pairing.create_code()
        return {
            "ok": True,
            **info,
            "backend_url": f"http://127.0.0.1:{settings.port}",
        }

    @app.post("/api/pairing/exchange")
    async def exchange_pairing_code(request: Request, payload: PairingExchangePayload) -> dict:
        if not _is_loopback(request):
            raise HTTPException(status_code=403, detail="扩展配对仅允许本机回环调用")
        client_ip = request.client.host if request.client else ""
        ok, err = pairing.exchange(payload.code, client_ip=client_ip)
        if not ok:
            raise HTTPException(status_code=400, detail=err)
        return {
            "ok": True,
            "api_token": settings.ingest_api_token,
            "backend_url": f"http://127.0.0.1:{settings.port}",
        }

    # ── Desktop Console (localhost only) ──────────────────────────────────

    @app.get("/console", response_class=HTMLResponse, dependencies=[Depends(require_local_console)])
    async def console_page() -> HTMLResponse:
        return HTMLResponse(
            console_html,
            headers=PRIVATE_HEADERS,
        )

    @app.get("/api/console/state", dependencies=[Depends(require_local_console)])
    async def console_state(
        collected: str = Query(default="all", pattern="^(all|uncollected|collected)$"),
        kind: str = Query(default="all", pattern="^(all|animated|static)$"),
        q: str = Query(default="", max_length=64),
        limit: int = Query(default=24, ge=1, le=60),
        before: Optional[int] = Query(default=None, gt=0),
    ) -> JSONResponse:
        rows = db.list_stickers(
            collected=collected, kind=kind, q=q.strip(), limit=limit + 1, before_id=before
        )
        page_rows = rows[:limit]
        next_before = page_rows[-1]["id"] if len(rows) > limit else None
        effective_limit = app.state.worker.effective_max_output_bytes()

        return JSONResponse(
            {
                "ok": True,
                "stats": db.get_stats(),
                "stickers": [_serialize_sticker(r) for r in page_rows],
                "next_before": next_before,
                "heartbeat": db.get_heartbeat(),
                "control": control_queue.snapshot(),
                "ffmpeg": {
                    "ok": app.state.ffmpeg_ok,
                    "info": app.state.ffmpeg_info,
                    "path": settings.ffmpeg_path,
                },
                "settings": {
                    "max_output_bytes": effective_limit,
                    "presets": {
                        "compat": PRESET_COMPAT_BYTES,
                        "hd": PRESET_HD_BYTES,
                    },
                    "port": settings.port,
                    "retention_hours": settings.retention_hours,
                },
                "network": _network_state(),
                "pairing": pairing.current_status(),
            },
            headers=PRIVATE_HEADERS,
        )

    @app.post("/api/console/settings", dependencies=[Depends(require_local_console)])
    async def update_console_settings(payload: ConsoleSettingsPayload) -> dict:
        if payload.max_output_bytes is not None:
            db.set_meta("max_output_bytes", str(payload.max_output_bytes))

        if payload.selected_lan_ip is not None:
            sel = payload.selected_lan_ip.strip()
            if sel and not is_valid_ipv4(sel):
                raise HTTPException(status_code=400, detail="选择的 IPv4 地址无效")
            db.set_meta("selected_lan_ip", sel)
            if sel and payload.custom_lan_ip is None:
                # Clear manual custom IP when user explicitly chooses another candidate from dropdown
                if sel != db.get_meta("custom_lan_ip"):
                    db.delete_meta("custom_lan_ip")

        if payload.custom_lan_ip is not None:
            custom = payload.custom_lan_ip.strip()
            if custom:
                if not is_valid_ipv4(custom):
                    raise HTTPException(status_code=400, detail="请输入有效的局域网 IPv4 地址（例如 192.168.1.10）")
                db.set_meta("custom_lan_ip", custom)
                db.set_meta("selected_lan_ip", custom)
            else:
                db.delete_meta("custom_lan_ip")

        if payload.reset_wall_key:
            settings.wall_access_key = secrets.token_urlsafe(18)
            save_local_secrets(settings.data_dir, settings.ingest_api_token, settings.wall_access_key)

        return {
            "ok": True,
            "max_output_bytes": app.state.worker.effective_max_output_bytes(),
            "network": _network_state(),
        }

    @app.post("/api/console/scan", dependencies=[Depends(require_local_console)])
    async def trigger_extension_scan() -> dict:
        cmd = control_queue.enqueue("scan")
        return {"ok": True, "command": cmd}

    @app.get("/api/console/qr.svg", dependencies=[Depends(require_local_console)])
    async def console_qr_svg(ip: Optional[str] = Query(default=None)) -> Response:
        net = _network_state()
        target_ip = ip.strip() if ip and is_valid_ipv4(ip) else str(net.get("active_ip") or "")
        if not target_ip:
            raise HTTPException(status_code=404, detail="尚未检测到可用局域网 IP")
        url = f"http://{target_ip}:{settings.port}/wall?k={quote(settings.wall_access_key, safe='')}"
        svg = generate_qr_svg(url)
        return Response(
            content=svg,
            media_type="image/svg+xml",
            headers={**PRIVATE_HEADERS, "X-Content-Type-Options": "nosniff"},
        )

    @app.post("/api/console/upload", dependencies=[Depends(require_local_console)])
    async def console_upload(file: UploadFile = File(...)) -> dict:
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="上传文件为空")
        if len(raw) > 30 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="单张图片不能超过 30 MiB")
        sha = hashlib.sha256(raw).hexdigest()
        sender_label = Path(file.filename or "本地上传").name[:60]
        sticker_id, _ = db.insert_sticker(
            douyin_msg_id=None,
            source_sha256=sha,
            source_type="upload",
            sender_label=sender_label,
        )
        max_bytes = app.state.worker.effective_max_output_bytes()
        try:
            loop = asyncio.get_running_loop()
            fn = partial(
                convert_sticker,
                raw,
                app.state.worker.media_dir,
                f"stk_{sticker_id}",
                settings.ffmpeg_path,
                max_bytes,
            )
            res = await loop.run_in_executor(None, fn)
            db.update_sticker_ready(
                sticker_id=sticker_id,
                source_sha256=sha,
                is_animated=res.is_animated,
                orig_format=res.orig_format,
                orig_size_bytes=len(raw),
                file_name=res.output_path.name,
                output_format=res.output_format,
                output_size_bytes=res.output_size_bytes,
                tier_used=res.tier_used,
            )
            return {
                "ok": True,
                "sticker": _serialize_sticker(db.get_sticker(sticker_id)),
            }
        except ConversionError as exc:
            db.update_sticker_failed(sticker_id, str(exc))
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/console/stickers/{sticker_id}/collect", dependencies=[Depends(require_local_console)])
    async def console_set_collected(sticker_id: int, payload: CollectPayload) -> dict:
        row = db.set_collected(sticker_id, payload.collected)
        if row is None:
            raise HTTPException(status_code=404, detail="表情不存在")
        return {"ok": True, "sticker": _serialize_sticker(row)}

    @app.post("/api/console/stickers/collect-all", dependencies=[Depends(require_local_console)])
    async def console_collect_all() -> dict:
        changed = db.mark_all_uncollected_as_collected()
        return {"ok": True, "updated": changed}

    @app.post("/api/console/stickers/clear-collected", dependencies=[Depends(require_local_console)])
    async def console_clear_collected() -> dict:
        files = db.delete_collected_stickers()
        for name in files:
            app.state.worker.delete_media_files(name)
        return {"ok": True, "deleted": len(files)}

    @app.delete("/api/console/stickers/{sticker_id}", dependencies=[Depends(require_local_console)])
    async def console_delete_sticker(sticker_id: int) -> dict:
        file_name = db.delete_sticker(sticker_id)
        if file_name is None:
            raise HTTPException(status_code=404, detail="表情不存在")
        app.state.worker.delete_media_files(file_name)
        return {"ok": True, "deleted_id": sticker_id}

    # ── Desktop Helpers (localhost only) ──────────────────────────────────

    @app.post("/api/desktop/open-folder", dependencies=[Depends(require_local_console)])
    async def desktop_open_folder() -> dict:
        return open_media_folder(app.state.worker.media_dir)

    @app.post("/api/desktop/reveal/{sticker_id}", dependencies=[Depends(require_local_console)])
    async def desktop_reveal_sticker(sticker_id: int) -> dict:
        row = db.get_sticker(sticker_id)
        if not row or not row.get("file_name"):
            raise HTTPException(status_code=404, detail="表情文件不存在")
        target = app.state.worker.resolve_media_path(row["file_name"])
        if target is None:
            raise HTTPException(status_code=404, detail="表情文件不存在")
        return reveal_media_file(target)

    @app.get("/api/export-zip", dependencies=[Depends(require_local_console)])
    async def export_zip(
        filter: str = Query(default="uncollected", pattern="^(uncollected|collected|all)$"),
        static_as_gif: bool = Query(default=False),
    ) -> Response:
        rows = db.list_stickers(collected=filter, ready_only=True, limit=500)
        zip_bytes, count = build_stickers_zip(
            rows,
            app.state.worker.resolve_media_path,
            app.state.worker.get_or_build_static_gif,
            static_as_gif=static_as_gif,
        )
        if count == 0:
            raise HTTPException(status_code=404, detail="当前筛选下没有可导出的表情")
        suffix = f"{filter}{'_gif' if static_as_gif else ''}"
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={
                **PRIVATE_HEADERS,
                "Content-Disposition": f'attachment; filename="wechat-stickers-{suffix}.zip"',
            },
        )

    # ── Mobile WeChat H5 Sticker Wall (LAN + Cookie/Key Auth) ─────────────

    @app.get("/wall", response_class=HTMLResponse)
    async def wall_page(request: Request, k: Optional[str] = Query(default=None)):
        if k is not None and hmac.compare_digest(k, settings.wall_access_key):
            resp = RedirectResponse(url="/wall", status_code=302, headers=PRIVATE_HEADERS)
            resp.set_cookie(
                key=WALL_COOKIE_NAME,
                value=settings.wall_access_key,
                httponly=True,
                samesite="lax",
                path="/wall",
                max_age=30 * 86400,
            )
            return resp
        if not (_is_loopback(request) or _has_valid_wall_key(request)):
            return _render_locked_wall_page()
        return HTMLResponse(
            wall_html,
            headers=PRIVATE_HEADERS,
        )

    @app.get("/wall/api/stickers", dependencies=[Depends(require_wall_or_local)])
    async def wall_stickers(
        collected: str = Query(default="uncollected", pattern="^(all|uncollected|collected)$"),
        kind: str = Query(default="all", pattern="^(all|animated|static)$"),
        limit: int = Query(default=30, ge=1, le=60),
        before: Optional[int] = Query(default=None, gt=0),
    ) -> JSONResponse:
        rows = db.list_stickers(
            collected=collected, kind=kind, ready_only=True, limit=limit + 1, before_id=before
        )
        page_rows = rows[:limit]
        next_before = page_rows[-1]["id"] if len(rows) > limit else None
        return JSONResponse(
            {
                "ok": True,
                "stats": db.get_stats(),
                "items": [_serialize_sticker(r) for r in page_rows],
                "next_before": next_before,
            },
            headers=PRIVATE_HEADERS,
        )

    @app.post("/wall/api/stickers/{sticker_id}/collect", dependencies=[Depends(require_wall_or_local)])
    async def wall_set_collected(sticker_id: int, payload: CollectPayload) -> dict:
        row = db.set_collected(sticker_id, payload.collected)
        if row is None:
            raise HTTPException(status_code=404, detail="表情不存在")
        return {"ok": True, "sticker": _serialize_sticker(row), "stats": db.get_stats()}

    def _resolve_sticker_file(sticker_id: int) -> tuple[Dict[str, Any], Path]:
        row = db.get_sticker(sticker_id)
        if not row or row["status"] != "ready" or not row.get("file_name"):
            raise HTTPException(status_code=404, detail="表情不存在或尚未就绪")
        target = app.state.worker.resolve_media_path(row["file_name"])
        if target is None:
            raise HTTPException(status_code=404, detail="表情文件已不存在")
        return row, target

    @app.get("/wall/thumb/{sticker_id}", dependencies=[Depends(require_wall_or_local)])
    def wall_thumb(sticker_id: int, request: Request) -> Response:
        _, target = _resolve_sticker_file(sticker_id)
        try:
            stat = target.stat()
            etag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'
            headers = {"ETag": etag, "Cache-Control": "private, max-age=600", "Referrer-Policy": "no-referrer"}
            if request.headers.get("if-none-match") == etag:
                return Response(status_code=304, headers=headers)
        except OSError as exc:
            raise HTTPException(status_code=404, detail="No preview available") from exc
        return thumbnail_response(target, headers)

    def _serve_wall_media(sticker_id: int, *, force_gif: bool) -> FileResponse:
        _, target = _resolve_sticker_file(sticker_id)
        media_base_headers = {
            "Cache-Control": "private, max-age=600",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
        }
        if force_gif and target.suffix.lower() != ".gif":
            try:
                gif_path = app.state.worker.get_or_build_static_gif(target)
            except ConversionError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            headers = {
                **media_base_headers,
                "Content-Disposition": f'inline; filename="sticker_{sticker_id}.gif"',
            }
            return FileResponse(gif_path, media_type="image/gif", headers=headers)
        ext = target.suffix.lower()
        media_type = MEDIA_TYPES.get(ext, "application/octet-stream")
        headers = {
            **media_base_headers,
            "Content-Disposition": f'inline; filename="sticker_{sticker_id}{ext}"',
        }
        return FileResponse(target, media_type=media_type, headers=headers)

    @app.get("/wall/media/{sticker_id:int}/sticker.gif", dependencies=[Depends(require_wall_or_local)])
    def wall_media_slash_gif(sticker_id: int, as_gif: bool = Query(default=True)) -> FileResponse:
        return _serve_wall_media(sticker_id, force_gif=True)

    @app.get("/wall/media/{sticker_id:int}.gif", dependencies=[Depends(require_wall_or_local)])
    def wall_media_gif(sticker_id: int, as_gif: bool = Query(default=True)) -> FileResponse:
        return _serve_wall_media(sticker_id, force_gif=True)

    @app.get("/wall/media/{sticker_id:int}", dependencies=[Depends(require_wall_or_local)])
    def wall_media(sticker_id: int, as_gif: bool = Query(default=False)) -> FileResponse:
        return _serve_wall_media(sticker_id, force_gif=as_gif)

    return app
