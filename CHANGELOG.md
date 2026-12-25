# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.0] - 2026-12-25

### Added
- **电脑端控制台深浅色主题切换器（`/console`）**：支持「跟随系统 / 浅色 / 深色」三态切换、自动记忆用户偏好（`localStorage`）、首屏前应用主题避免闪烁，并在「跟随系统」模式下实时响应系统配色变化；同时保留局域网二维码白底以确保微信扫码稳定可用。

### Changed
- **控制台深浅色视觉与响应式布局优化**：全量适配控制台深色/浅色配色（卡片、按钮、输入框、状态标签、缩略图预览底纹与弹窗），并优化中窄屏顶栏导航、按钮组及缩略图响应布局（验证覆盖 1440 / 1024 / 390 / 320px 视口）。

### Documentation
- **全面重构 `README.md` 与品牌视觉展示**：新增深浅双主题纯矢量 SVG 横幅、4 张脱敏实机运行截图（桌面控制台、扩展弹窗、移动端表情墙列表与详情页）、3 枚动态工程徽章（Release / CI / License）、5 项快捷导航、分平台快速开始指引、原生纵向 Mermaid 架构图、技术栈与目录结构、网络/安全边界说明及折叠 FAQ。

## [1.0.0] - 2026-12-24

### Added
- **6 档 FFmpeg 自适应动图压缩引擎**：支持抖音动画 WebP / GIF 解码与逐档调色板压缩，默认 1 MiB 微信高兼容档，控制台支持一键切换 2.5 MiB 高清档。
- **静图实时转双帧 GIF89a（`?as_gif=1` / `/sticker.gif` 路由）**：生成真实像素差异的 2 帧循环 GIF89a，兼容 iOS / Android 微信长按直接发送并添加为自定义表情。
- **Chrome / Edge MV3 浏览器扩展**：
  - 支持单账号模式（默认开启「采集我发出的表情」）与双账号模式；
  - 严格区分聊天消息气泡与表情面板/收藏夹弹窗，防止误采无关图片；
  - 6 位一次性配对码免手改 `.env` 一键连接，内置 30 秒 Service Worker 自愈看门狗。
- **抗代理干扰的局域网二维码与微信 H5 表情墙**：
  - 自动探测真实 Wi-Fi / 以太网 IPv4，过滤 Clash / Mihomo / VPN / Tailscale / WSL / Hyper-V / Docker / VMware 虚拟网卡，支持控制台手动切换网卡与离线 SVG 二维码；
  - 手机微信扫码即入 H5 表情墙，支持未收/已收筛选、长按收图与自动切换下一张。
- **本机优先安全架构与电脑端控制台**：
  - `/console`、配对与本地文件操作默认仅限 `127.0.0.1` 访问，首次启动自动生成高熵随机本地密钥；
  - 支持本地拖拽上传转码、一键打开输出目录、单图定位与批量导出 ZIP（可选静图转 GIF）。
- **一键启动与容器化部署**：
  - 提供 Windows `start.bat`（内置旧进程端口自动替换检测）、macOS/Linux `start.sh`；
  - 提供 `Dockerfile`（非 root `gosu` 入口 + 健康检查）、`docker-compose.yml` 与宿主机局域网 IP 自动探测脚本 `docker-up.ps1` / `docker-up.sh`。
- **自动化测试与发布门禁**：完善后端 `pytest`、扩展 `node --test`、安全扫描脚本 `scripts/check_secrets.py` 与 GitHub Actions CI 工作流。

[1.1.0]: https://github.com/qngming717-hub/jiege-biaoqing/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/qngming717-hub/jiege-biaoqing/releases/tag/v1.0.0
