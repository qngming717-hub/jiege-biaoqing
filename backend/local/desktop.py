"""Zone 2 (Local-First): Desktop folder reveal & batch ZIP export for WeChat PC drag-and-drop."""
from __future__ import annotations

import io
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Optional, Tuple

from backend.local.network import is_running_in_docker


def open_media_folder(media_dir: Path, *, in_docker: Optional[bool] = None) -> Dict[str, Any]:
    docker_mode = is_running_in_docker() if in_docker is None else in_docker
    target = Path(media_dir).resolve()
    target.mkdir(parents=True, exist_ok=True)
    if docker_mode:
        return {
            "ok": False,
            "in_docker": True,
            "path": "./data/media",
            "detail": "当前运行在 Docker 容器内，请直接打开宿主机项目目录中的 data/media 文件夹，或使用「打包下载 ZIP」。",
        }
    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer", str(target)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])
        return {"ok": True, "in_docker": False, "path": str(target)}
    except OSError as exc:
        return {"ok": False, "in_docker": False, "path": str(target), "detail": f"无法打开文件管理器: {exc}"}


def reveal_media_file(file_path: Path, *, in_docker: Optional[bool] = None) -> Dict[str, Any]:
    docker_mode = is_running_in_docker() if in_docker is None else in_docker
    target = Path(file_path).resolve()
    if docker_mode:
        return {
            "ok": False,
            "in_docker": True,
            "path": f"./data/media/{target.name}",
            "detail": "当前运行在 Docker 容器内，请在宿主机 data/media 目录查看该文件。",
        }
    if not target.is_file():
        return {"ok": False, "in_docker": False, "detail": "文件不存在"}
    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer", f"/select,{target}"])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target.parent)])
        return {"ok": True, "in_docker": False, "path": str(target)}
    except OSError as exc:
        return {"ok": False, "in_docker": False, "path": str(target), "detail": f"无法定位文件: {exc}"}


def build_stickers_zip(
    rows: Iterable[Dict[str, Any]],
    resolve_media: Callable[[str], Optional[Path]],
    get_static_gif: Callable[[Path], Path],
    *,
    static_as_gif: bool = False,
) -> Tuple[bytes, int]:
    """Package ready stickers into an in-memory ZIP archive for quick drag-and-drop into PC WeChat."""
    buf = io.BytesIO()
    count = 0
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_STORED) as zf:
        for row in rows:
            src = resolve_media(row.get("file_name") or "")
            if src is None:
                continue
            sid = row["id"]
            is_anim = bool(row.get("is_animated"))
            if static_as_gif and not is_anim and src.suffix.lower() != ".gif":
                try:
                    gif_path = get_static_gif(src)
                    arc_name = f"sticker_{sid:04d}_wechat.gif"
                    zf.write(gif_path, arcname=arc_name)
                    count += 1
                    continue
                except Exception:
                    pass
            kind_tag = "anim" if is_anim else "static"
            arc_name = f"sticker_{sid:04d}_{kind_tag}{src.suffix.lower()}"
            zf.write(src, arcname=arc_name)
            count += 1
    return buf.getvalue(), count
