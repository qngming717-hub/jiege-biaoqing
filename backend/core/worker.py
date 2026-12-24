"""Zone 1 (Upstream Core): Async sticker transcoding worker (pure local, zero WeChat deps)."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from functools import partial
from pathlib import Path
from typing import Optional, Set

import httpx

from backend.config import Settings
from backend.core.converter import ConversionError, convert_sticker, static_to_gif
from backend.local.db import LocalDatabase

logger = logging.getLogger(__name__)
STATIC_GIF_CACHE_VERSION = "v2"


class StickerWorker:
    def __init__(self, settings: Settings, db: LocalDatabase) -> None:
        self.settings = settings
        self.db = db
        self._sem: Optional[asyncio.Semaphore] = None
        self._tasks: Set[asyncio.Task] = set()
        self._cleanup_task: Optional[asyncio.Task] = None

    @property
    def media_dir(self) -> Path:
        return self.settings.data_dir / "media"

    @property
    def gif_cache_dir(self) -> Path:
        return self.settings.data_dir / "gif_cache"

    def start(self) -> None:
        self._sem = asyncio.Semaphore(max(1, self.settings.max_ffmpeg_concurrency))
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.gif_cache_dir.mkdir(parents=True, exist_ok=True)
        if self.settings.retention_hours > 0:
            self._cleanup_task = asyncio.create_task(self._cleanup_loop())

    async def stop(self) -> None:
        if self._cleanup_task is not None:
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass
            self._cleanup_task = None
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    def effective_max_output_bytes(self) -> int:
        raw = self.db.get_meta("max_output_bytes")
        if raw:
            try:
                val = int(raw)
                if 65_536 <= val <= 10 * 1024 * 1024:
                    return val
            except ValueError:
                pass
        return self.settings.max_output_bytes

    def resolve_media_path(self, file_name: str) -> Optional[Path]:
        if not file_name:
            return None
        safe_name = Path(file_name).name
        if safe_name != file_name:
            return None
        target = (self.media_dir / safe_name).resolve()
        try:
            if target.parent != self.media_dir.resolve() or target.is_symlink() or not target.is_file():
                return None
        except OSError:
            return None
        return target

    def get_or_build_static_gif(self, source_path: Path) -> Path:
        """Convert a static image into a versioned cached 2-frame GIF89a inside data/gif_cache/."""
        self.gif_cache_dir.mkdir(parents=True, exist_ok=True)
        cache_name = f"{STATIC_GIF_CACHE_VERSION}_{source_path.stem}.gif"
        cache_path = (self.gif_cache_dir / cache_name).resolve()
        if cache_path.parent != self.gif_cache_dir.resolve():
            raise ConversionError("Invalid gif cache path")
        if cache_path.is_file():
            try:
                if cache_path.stat().st_mtime >= source_path.stat().st_mtime:
                    return cache_path
            except OSError:
                pass
        data = static_to_gif(source_path)
        tmp_path = self.gif_cache_dir / f".{STATIC_GIF_CACHE_VERSION}_{source_path.stem}.{time.time_ns()}.tmp"
        try:
            tmp_path.write_bytes(data)
            tmp_path.replace(cache_path)
        finally:
            tmp_path.unlink(missing_ok=True)
        return cache_path

    def delete_media_files(self, file_name: str) -> None:
        if not file_name:
            return
        safe_name = Path(file_name).name
        stem = Path(safe_name).stem
        for target in (
            self.media_dir / safe_name,
            self.gif_cache_dir / f"{stem}.gif",
            self.gif_cache_dir / f"{STATIC_GIF_CACHE_VERSION}_{stem}.gif",
        ):
            try:
                target.unlink(missing_ok=True)
            except OSError:
                logger.warning("Failed to delete media file: %s", target)

    def enqueue(
        self,
        sticker_id: int,
        raw_bytes: Optional[bytes] = None,
        image_url: Optional[str] = None,
    ) -> asyncio.Task:
        task = asyncio.create_task(
            self.process_one(sticker_id, raw_bytes=raw_bytes, image_url=image_url)
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _download_url(self, image_url: str) -> bytes:
        headers = {
            "Referer": "https://www.douyin.com/",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
            ),
        }
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as hc:
            resp = await hc.get(image_url, headers=headers)
            resp.raise_for_status()
            return resp.content

    async def process_one(
        self,
        sticker_id: int,
        raw_bytes: Optional[bytes] = None,
        image_url: Optional[str] = None,
    ) -> None:
        if self._sem is None:
            self._sem = asyncio.Semaphore(max(1, self.settings.max_ffmpeg_concurrency))

        try:
            if raw_bytes is None:
                if not image_url:
                    raise ConversionError("Neither image_base64 nor image_url provided")
                raw_bytes = await self._download_url(image_url)

            content_hash = hashlib.sha256(raw_bytes).hexdigest()
            max_bytes = self.effective_max_output_bytes()
            loop = asyncio.get_running_loop()
            async with self._sem:
                fn = partial(
                    convert_sticker,
                    raw_bytes,
                    self.media_dir,
                    f"stk_{sticker_id}",
                    self.settings.ffmpeg_path,
                    max_bytes,
                )
                result = await loop.run_in_executor(None, fn)

            self.db.update_sticker_ready(
                sticker_id=sticker_id,
                source_sha256=content_hash,
                is_animated=result.is_animated,
                orig_format=result.orig_format,
                orig_size_bytes=len(raw_bytes),
                file_name=result.output_path.name,
                output_format=result.output_format,
                output_size_bytes=result.output_size_bytes,
                tier_used=result.tier_used,
            )
        except Exception as exc:
            logger.exception("Sticker %s processing failed", sticker_id)
            self.db.update_sticker_failed(sticker_id, str(exc))

    def run_cleanup_once(self) -> int:
        if self.settings.retention_hours <= 0:
            return 0
        cutoff = time.time() - self.settings.retention_hours * 3600
        file_names = self.db.expire_old_stickers(cutoff)
        removed = 0
        for name in file_names:
            target = self.media_dir / Path(name).name
            if target.exists() and target.is_file():
                try:
                    target.unlink()
                    removed += 1
                except OSError:
                    logger.warning("Failed to unlink expired media file: %s", target)
            stem = Path(name).stem
            for gif_cached in (
                self.gif_cache_dir / f"{stem}.gif",
                self.gif_cache_dir / f"{STATIC_GIF_CACHE_VERSION}_{stem}.gif",
            ):
                try:
                    gif_cached.unlink(missing_ok=True)
                except OSError:
                    pass
        return removed

    async def _cleanup_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(6 * 3600)
                self.run_cleanup_once()
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Periodic media cleanup failed")
