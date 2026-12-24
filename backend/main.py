"""Zone 2 (Local-First): Entrypoint for Douyin-to-WeChat Sticker Local."""
from __future__ import annotations

import logging

import uvicorn

from backend.app import create_app, redact_wall_key_query
from backend.config import load_settings
from backend.core.converter import check_ffmpeg_available
from backend.local.network import discover_lan_network


def _print_startup_banner(settings) -> None:
    ffmpeg_ok, ffmpeg_info = check_ffmpeg_available(settings.ffmpeg_path)
    net = discover_lan_network(
        port=settings.port,
        env_host_ip=settings.host_lan_ip,
        env_candidates=settings.host_lan_candidates,
    )
    active_ip = net.get("active_ip") or "<未检测到局域网IP>"
    console_url = f"http://127.0.0.1:{settings.port}/console"
    wall_url = f"http://{active_ip}:{settings.port}/wall"

    print("\n" + "=" * 66)
    print("  抖音表情包转微信助手 · 纯本地开源版 (L1)")
    print("=" * 66)
    print(f"  电脑控制台 (请用电脑浏览器打开): {console_url}")
    print(f"  手机局域网表情墙 (请扫控制台二维码): {wall_url}")
    print(f"  FFmpeg 状态: {'已就绪 (' + ffmpeg_info[:42] + ')' if ffmpeg_ok else '未检测到! ' + ffmpeg_info}")
    print(f"  默认动图上限: {settings.max_output_bytes / (1024 * 1024):.1f} MiB (可在控制台切换 1 MiB / 2.5 MiB)")
    if net.get("lan_ip_needs_confirm"):
        print("  [提示] 检测到运行在 Docker 中，请使用 docker-up 脚本或在控制台填入电脑局域网 IP。")
    print(f"  [提示] 若手机扫码无法打开，请检查系统防火墙是否放行 TCP {settings.port} 端口。")
    print("=" * 66 + "\n", flush=True)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    settings = load_settings()
    _print_startup_banner(settings)
    app = create_app(settings)
    logging.getLogger("uvicorn.access").addFilter(redact_wall_key_query)
    uvicorn.run(app, host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
