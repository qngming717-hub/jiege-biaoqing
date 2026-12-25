<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/banner-light.svg" />
  <img src="docs/assets/banner-light.svg" alt="接个表情：电脑转码并通过局域网传图至手机微信" width="840" />
</picture>

<h1>接个表情 · Jiege Biaoqing</h1>

<p>
  纯本地表情包转换工具：电脑将抖音私信或本地图转为微信兼容格式，支持局域网微信扫码与电脑导出，零云服务器、零公众号。
</p>

<p>
  <a href="https://github.com/qngming717-hub/jiege-biaoqing/releases/latest">
    <img src="https://img.shields.io/github/v/release/qngming717-hub/jiege-biaoqing?style=flat-square&color=0F766E&label=Release" alt="Latest Release" />
  </a>
  <a href="https://github.com/qngming717-hub/jiege-biaoqing/actions/workflows/ci.yml">
    <img src="https://img.shields.io/github/actions/workflow/status/qngming717-hub/jiege-biaoqing/ci.yml?branch=main&style=flat-square&label=CI" alt="CI Status" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/github/license/qngming717-hub/jiege-biaoqing?style=flat-square&color=243B53&label=License" alt="MIT License" />
  </a>
</p>

<p>
  <a href="#实机预览">预览</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#使用步骤">使用步骤</a> ·
  <a href="#常见问题">常见问题</a> ·
  <a href="#开发贡献">开发贡献</a>
</p>

</div>

---

## 实机预览

<p align="center">
  <a href="docs/assets/preview-console.png">
    <img src="docs/assets/preview-console.png" alt="接个表情桌面本地控制台实机截图" width="100%" />
  </a>
</p>

<p align="center">
  <sub>桌面本地控制台（<code>/console</code>）实拍（点击可查看原图）。使用独立演示环境与原创测试样本录制，右侧二维码区域已用实色完全遮挡并经扫码检查（演示占位）；扩展弹窗与手机宽度浏览器表情墙预览见下文对应使用步骤。</sub>
</p>

---

## 核心能力

| 能力 | 说明 |
| --- | --- |
| **体积目标自适应转码** | 应用内置 **1 MiB（默认兼容预设）** 与 **2.5 MiB（高清预设）**，切换后对后续新转码（含初始静图压缩）生效；并非微信全版本官方硬限制。最长边 `≤ 480 px` 且字节数 `≤ min(目标, 1,500,000)` 的多帧小动图 GIF 直接通过；动画 WebP 或需重编码的动图通过 FFmpeg 按 6 档逐档压缩，6 档仍超限则报错，不产出超限成品。 |
| **静图实时转双帧 GIF89a** | 移动端 H5 表情墙内置「静图转 GIF」开关（`?as_gif=1`，独立默认 1 MiB 上限），将静图封装为含真实像素差异的 2 帧循环 GIF89a，便于在微信中长按转发后添加为自定义表情（不承诺所有微信版本均可添加）。 |
| **本地拖拽直传 + 可选扩展** | 首次使用可跳过浏览器扩展，直接向控制台拖入本地图片验证转码。需要自动采集抖音私信时，可选装 Chrome / Edge MV3 扩展，默认开启「采集我发出的表情」（单账号可用），并通过同机 6 位一次性配对码连接。 |
| **局域网网卡优选与双端取图** | 自动按优先级排序本机 IPv4（优先物理 Wi-Fi / 以太网，降低 Clash / VPN / WSL / Docker / VM 虚拟网卡优先级，不保证所有网络环境绝对过滤干净），生成离线 SVG 二维码；手机扫码进入 H5 表情墙，电脑端可打开输出目录或导出 ZIP。 |
| **本地优先的权限隔离** | 转码、存储与局域网分发均在本机完成。管理路由默认按请求来源 IP 限制仅允许本机回环访问，手机表情墙采用自动生成的高熵随机密钥与 `HttpOnly` Cookie。 |

<details>
<summary>展开查看 6 档 FFmpeg 动图压缩参数</summary>

动画 WebP 或未命中直通条件的动图由 `backend/core/converter.py` 从 Tier 1 向 Tier 6 顺序压缩，满足当前体积目标即停止；6 档均无法达标时报错失败：

| 档位 | 最大边长 | 帧率 | 最大调色板色数 |
| --- | --- | --- | --- |
| Tier 1 | 480 px | 15 fps | 256 色 |
| Tier 2 | 360 px | 12 fps | 128 色 |
| Tier 3 | 280 px | 10 fps | 96 色 |
| Tier 4 | 240 px | 8 fps | 64 色 |
| Tier 5 | 200 px | 8 fps | 48 色 |
| Tier 6 | 160 px | 6 fps | 32 色 |

</details>

---

## 快速开始

### 启动方式速选

| 方式 | 适用平台 | 宿主机依赖 | 启动入口 |
| --- | --- | --- | --- |
| **Windows 原生（推荐）** | Windows 10 / 11 | Python 3.10+（含 `venv`/`pip`）、FFmpeg（支持便携 `bin\ffmpeg.exe`） | 双击 `start.bat` |
| **macOS / Linux 原生** | macOS / Linux | Python 3.10+（Debian/Ubuntu 需 `python3-venv`）、FFmpeg | `bash start.sh` |
| **Docker Compose（进阶）** | Linux / Windows / macOS | Docker 及 `docker compose` 子命令（镜像内置 Python 3.12 + FFmpeg） | `.\docker-up.ps1` 或 `bash docker-up.sh` |

### 第 0 步：区分源码与预打包扩展包

- **完整项目源码（运行后端必需）**：包含后端服务、启动脚本、Docker 配置及 `extension/` 目录。
  ```bash
  git clone https://github.com/qngming717-hub/jiege-biaoqing.git
  cd jiege-biaoqing
  ```
  未安装 Git 可在仓库页面点击 **Code → Download ZIP** 解压到本地可写目录。
- **Release 预打包扩展包（可选，仅含扩展）**：[v1.0.0 Release](https://github.com/qngming717-hub/jiege-biaoqing/releases/tag/v1.0.0) 中的 `jiege-biaoqing-extension-v1.0.0.zip` 仅包含浏览器扩展根目录的 9 个文件（加载时请选择包含 `manifest.json` 的目录），**不含后端服务**，仍需配合上方完整源码或 Docker 启动本机服务。

> [!NOTE]
> 首次原生启动需要可写项目目录并联网安装 Python 依赖；**默认不必复制 `.env.example` 为 `.env`**，程序会自动生成高熵随机密钥并存入 `./data/.local-secrets.json`。

### 方式一：Windows 原生启动（推荐）

1. 安装 **Python 3.10+**（勾选 `Add Python to PATH`）和 **FFmpeg**：
   - 终端安装：`winget install Gyan.FFmpeg`
   - 便携免装：将 `ffmpeg.exe` 放入项目目录的 `bin\ffmpeg.exe`
2. 双击根目录 **`start.bat`**（自动创建 `.venv`、安装依赖；若端口被同项目旧后端占用会尝试替换旧进程，运行期间请保留启动窗口，关闭窗口即停止服务）。`start.bat --check` 会检查环境并按需创建 `.venv`、安装依赖，但不会启动服务。
3. 浏览器通常会自动打开 **`http://127.0.0.1:8765/console`**（未自动打开时请手动访问）。打开后确认右上角显示绿色 **「FFmpeg 就绪」**，或访问 `http://127.0.0.1:8765/health` 确认 `"ffmpeg_ok": true`。

> [!TIP]
> **关于 FFmpeg 缺失时的行为**：缺 FFmpeg 时服务仍可启动，`start.bat --check` 可通过，`/health` 仍返回 `200`（但 `"ffmpeg_ok": false`）；此时静图处理、静图转双帧 GIF 与符合条件的多帧小动图 GIF 直通仍可用，但上传动画 WebP 或需重编码的动图会返回 `422`。验证 FFmpeg 转码链路建议直接拖入一张**动画 WebP** 检查 GIF 成品。

### 方式二：macOS / Linux 原生启动

1. 安装 Python 3.10+（Debian / Ubuntu 如缺少 `venv` 模块需同时安装 `python3-venv`）与 FFmpeg：
   ```bash
   # macOS
   brew install ffmpeg

   # Ubuntu / Debian
   sudo apt-get update && sudo apt-get install -y ffmpeg python3-venv
   ```
2. 使用 `bash` 启动（仓库内脚本默认无可执行权限位，也可先 `chmod +x start.sh`）：
   ```bash
   bash start.sh
   ```
3. 启动后在浏览器访问 **`http://127.0.0.1:8765/console`**，并按上文确认 `FFmpeg 就绪`。

### 方式三：Docker Compose 部署

需宿主机安装 Docker 且支持 `docker compose` 子命令：

- **Windows（PowerShell）**：运行 `.\docker-up.ps1`（自动探测并注入 `HOST_LAN_IP` 与 `HOST_LAN_CANDIDATES`）。
- **macOS / Linux**：运行 `bash docker-up.sh`（仅注入 `HOST_LAN_IP`，自动探测需系统安装 `python3`，否则可手工传入 `HOST_LAN_IP=...`）。
- **直接启动**：运行 `docker compose up -d --build`；待控制台可访问后，可在右侧手动填入宿主机局域网 IP 以生成二维码。

> [!WARNING]
> **Docker 部署限制说明**
> - **桥接网络可能导致控制台与配对返回 `403`**：在 Docker Desktop（Windows / macOS）或默认桥接网络下，宿主访问容器时的来源 IP 可能变为网桥网关而非 `127.0.0.1`。`HOST_LAN_IP` 仅影响候选地址与二维码，不能解除回环鉴权；开启 `ALLOW_REMOTE_CONSOLE=true` 仅放宽控制台、建码与导出等管理路由，**仍不解除 `/api/pairing/exchange` 配对兑换与 `/api/control` 控制轮询的回环校验**（不推荐开启）。Linux 可在 `docker-compose.yml` 中启用 `network_mode: host` 并**同时注释 `ports` 段**；Windows / macOS 遇 `403` 建议回退原生启动。
> - **配置与桌面能力差异**：`docker-compose.yml` 固定了 `HOST=0.0.0.0`、`DATA_DIR=/app/data` 且未透传 `FFMPEG_PATH`；容器内控制台按钮为 **「查看容器目录提示」**，不提供单图定位，取图请访问宿主机 `./data/media` 或使用「打包 ZIP」。

<details>
<summary>展开查看可选环境变量配置（.env.example）</summary>

> 注：下表对应原生运行的 `.env` 配置；Docker Compose 中 `HOST`、`DATA_DIR` 已在 `docker-compose.yml` 固定且未透传 `FFMPEG_PATH`。

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `HOST` | `0.0.0.0` | 监听地址；默认 `0.0.0.0` 供互通局域网内的手机访问 `/wall` |
| `PORT` | `8765` | HTTP 端口（若修改端口，浏览器扩展需在「高级设置」同步本机地址） |
| `DATA_DIR` | `data` | 本地 SQLite 数据库、媒体文件与双帧 GIF 缓存目录 |
| `FFMPEG_PATH` | `ffmpeg` | FFmpeg 路径；默认依次探测 `./bin`、`PATH` 与 WinGet / Scoop |
| `MAX_OUTPUT_BYTES` | `1048576` | 默认体积目标（同时作用于动图与初始静图；控制台切换后的持久化值优先） |
| `MAX_FFMPEG_CONCURRENCY` | `2` | 后台扩展采集队列的转码并发上限（控制台手动上传走独立执行器） |
| `RETENTION_HOURS` | `0` | 自动清理保留时长（小时，`0` 为不自动清理） |
| `INGEST_API_TOKEN` | 留空自动生成 | 扩展上传与心跳鉴权令牌（持久化至 `./data/.local-secrets.json`） |
| `WALL_ACCESS_KEY` | 留空自动生成 | 表情墙访问密钥；若在环境变量/`.env` 固定此值，重启后优先加载固定值 |
| `HOST_LAN_IP` | 留空自动探测 | 显式指定宿主机局域网 IPv4（Docker 环境下生成二维码用） |
| `HOST_LAN_CANDIDATES` | 留空 | 宿主机候选网卡列表（仅 `docker-up.ps1` 自动注入） |
| `ALLOW_REMOTE_CONSOLE` | `false` | 是否放宽管理路由回环限制（仍不放宽配对兑换与控制轮询；建议保持 `false`） |

</details>

---

## 使用步骤

> [!TIP]
> **零扩展快速验证**：服务启动后，可直接向控制台拖入**单张不超过 30 MiB** 的本地测试图（拖入多个文件仅处理首个），点击卡片缩略图或右上角「在电脑预览表情墙」检查成品；验证 FFmpeg 转码建议优先选用**动画 WebP**。

### 第 1 步：加载浏览器扩展并配对（自动采集抖音私信时可选）

1. 打开 Chrome（`chrome://extensions/`）或 Edge（`edge://extensions/`），开启 **「开发人员模式」**。
2. 点击 **「加载解压缩的扩展」**，选择包含 `manifest.json` 的目录（源码中的 `extension/` 或解压后的 Release 扩展包目录）。
3. 在同一台电脑的控制台点击右上角 **「配对扩展」**，获取 **6 位一次性配对码**（5 分钟有效、消费即废，带防爆破限流）。
4. 点击浏览器扩展图标输入 6 位码并点 **「一键配对」**（若修改了默认端口，请先在扩展「高级设置」同步本机后端地址）。
   - **提示**：扩展弹窗显示「已配对」仅表示本地存有 API 令牌，不能证明后端此刻在线或已出图；实际采集时可点击扩展内 **「立刻扫描私信」**（对应控制台顶栏远程触发按钮为 **「立即扫描」**），再到控制台确认成品。

<p align="center">
  <a href="docs/assets/preview-extension.png">
    <img src="docs/assets/preview-extension.png" alt="Chrome/Edge MV3 浏览器扩展弹窗实机预览" width="360" />
  </a>
</p>

<p align="center">
  <sub>Chrome / Edge MV3 扩展弹窗界面（点击查看原图，已脱敏演示状态，隐藏配对码与密钥）。</sub>
</p>

### 第 2 步：在抖音网页版私信采集

1. 在电脑浏览器登录抖音网页版私信页（`https://www.douyin.com/chat`）并**保持目标会话已加载**。
2. 按需在扩展弹窗选择采集模式：
   - **「采集我发出的表情」**（默认开启）：单抖音账号自用时，在已加载的目标会话中发出收藏的表情后，可在控制台核验入库成品。
   - **「自动切换未读私信会话」**（默认关闭）：双账号仅收他人消息时可关闭上一项并按需开启此开关。
3. 采集阶段扩展及后端仍需访问抖音网页与字节图片 CDN（`douyin.com` / `douyinpic.com` / `byteimg.com`）；扩展使用 `storage`、`tabs`、`scripting`、`alarms` 权限匹配抖音站点，默认向本机后端提交采集到的图片或图片链接、消息标识与发送者标签，并同步心跳及控制状态。

### 第 3 步：手机微信扫码或电脑端收图

- **手机微信收图**：保持本机后端持续运行，确保手机与电脑处于互通的可信局域网（电脑可使用有线网线）。用微信 **「扫一扫」** 扫描控制台二维码打开 H5 表情墙：
  1. 建议保持顶部 **「静图转 GIF」** 开启；
  2. 点开表情详情 → **长按图片 → 发送给朋友（选择「文件传输助手」）**；
  3. 前往「文件传输助手」聊天窗 → **长按刚发出的表情 → 添加到表情**（具体菜单文案以微信客户端实际显示为准）；
  4. 点击底部 **「标为已收」** 记录本地状态（仅在「未收」筛选下、刚标为已收且当前列表仍有下一项时自动切换下一张；「已收」仅写入本地 SQLite，不会同步微信收藏状态）。
- **电脑端收图**：原生模式可在控制台点击 **「打开表情目录」** 直接取图；或点击 **「打包 ZIP」**（默认导出仅未收，按入库 ID 倒序取至多 **500 条**就绪记录，缺失源文件会跳过；勾选静图转 GIF 时若个别文件转换失败可保留原图），**下载后先解压 ZIP，再将图片文件拖入**电脑版微信「文件传输助手」添加。

<table>
  <tr>
    <td align="center" width="50%">
      <a href="docs/assets/preview-wall-mobile.png">
        <img src="docs/assets/preview-wall-mobile.png" alt="移动端 H5 表情墙列表页（390px 浏览器视口预览）" width="280" />
      </a>
      <br />
      <sub><b>表情墙列表页</b>（390px 手机宽度浏览器预览，点击看原图）</sub>
    </td>
    <td align="center" width="50%">
      <a href="docs/assets/preview-wall-viewer.png">
        <img src="docs/assets/preview-wall-viewer.png" alt="移动端 H5 表情墙详情页（390px 浏览器视口预览）" width="280" />
      </a>
      <br />
      <sub><b>详情收图页</b>（390px 手机宽度浏览器预览，点击看原图）</sub>
    </td>
  </tr>
</table>

<p align="center">
  <sub>以上两张为桌面浏览器模拟 390px 手机宽度视口实拍，非手机微信真机截图；系统浏览器打开时会提示改用微信「扫一扫」。</sub>
</p>

---

## 技术架构与安全边界

### 工作流程（本地数据流）

```mermaid
flowchart TB
    A["抖音网页版私信<br/>Chrome / Edge + MV3 扩展"] -->|"访问抖音与 CDN 采集<br/>同机 6 位一次码配对提交"| B["本机 FastAPI 后端<br/>默认监听 0.0.0.0:8765"]
    U["本地拖拽上传<br/>单张 <= 30 MiB"] -->|"跳过扩展直接验证"| B
    B -->|"Pillow + FFmpeg<br/>小 GIF 直通 / 6 档压缩 / 双帧 GIF89a"| C["本地存储<br/>SQLite + ./data/media"]
    C -->|"控制台 /console (默认限回环)<br/>打开目录 / 解压 ZIP 拖入"| D["电脑版微信<br/>文件传输助手"]
    C -->|"H5 表情墙 /wall (高熵密钥 + HttpOnly Cookie)<br/>互通局域网微信扫码"| E["手机微信<br/>长按转发文件传输助手 → 聊天中长按添加"]
```

### 网络与安全边界

> [!IMPORTANT]
> 本项目采用局域网**明文 HTTP（非加密传输）**，仅适用于**可信的家庭或办公局域网**。二维码、扫码链接与服务日志均不宜公开，**请勿将 `8765` 端口映射到公网**。

| 接口与边界 | 实际机制 |
| --- | --- |
| **监听地址与管理面** | 服务默认监听 `0.0.0.0:8765`；`/console`、配对建码、目录打开与 ZIP 导出等管理路由**默认**按来源 IP 限本机回环访问；`/api/pairing/exchange` 与 `/api/control` 始终校验本机回环。 |
| **健康检查与扩展接口** | `GET /health` **无需鉴权且返回心跳状态**；扩展入库（`/api/ingest/sticker`）与心跳（`/api/heartbeat`）需 `X-API-Token` 鉴权。 |
| **表情墙鉴权与日志范围** | 扫码访问 `/wall?k=...` 后写入 `HttpOnly` Cookie；程序仅对 `/wall` 路由的 Uvicorn 访问日志查询串做脱敏（不承诺覆盖全部日志，例如 `/api/console/qr.svg` 请求的 `v` 参数含编码后的墙链接，不在过滤范围内）。 |
| **重置密钥生效范围** | 控制台「重置二维码密钥」会立即使旧密钥失效并更新 `./data/.local-secrets.json`；若在环境变量或 `.env` 中固定了 `WALL_ACCESS_KEY`，该重置**仅对当前运行生效**，重启后仍优先加载固定值。 |

<details>
<summary>展开查看技术栈与核心目录结构</summary>

**技术栈**

| 层级 | 技术选型 |
| --- | --- |
| 浏览器扩展 | Chrome / Edge Manifest V3、原生 JavaScript |
| 本地后端与存储 | Python 3.10+、FastAPI、Uvicorn、SQLite |
| 媒体与二维码 | Pillow、FFmpeg、Segno |
| 界面与交付 | 服务端直出 HTML/CSS/JS、Docker Compose、pytest、Node `node:test`、GitHub Actions |

**核心目录结构**

```text
jiege-biaoqing/
├── backend/
│   ├── app.py                # FastAPI 路由、回环限制、Cookie 鉴权与接口入口
│   ├── config.py             # 配置加载、FFmpeg 探测与随机密钥初始化
│   ├── main.py               # Uvicorn 启动入口
│   ├── core/                 # 转码引擎（6 档 FFmpeg / 小 GIF 直通 / 双帧 GIF89a）、缩略图、Worker
│   ├── local/                # SQLite、局域网网卡排序、6 位配对码、端口保护与 ZIP 导出
│   └── templates/            # 桌面控制台（console.html）与移动端 H5 表情墙（wall.html）
├── extension/                # Chrome / Edge MV3 扩展（manifest / parser / scanner / popup）
├── scripts/check_secrets.py  # 开源卫生、2 MiB 单文件上限与敏感信息扫描门禁
├── tests/                    # 后端 pytest 测试集与扩展 Node 单元测试集
├── docs/assets/              # README 品牌视觉与脱敏实机预览图
├── start.bat / start.sh      # 原生启动脚本
└── Dockerfile / docker-compose.yml / docker-up.ps1 / docker-up.sh
```

</details>

---

## 常见问题

<details>
<summary><b>1. 手机微信扫码打不开表情墙页面？</b></summary>

- 确认手机与电脑处于互通局域网且路由器未开启 AP 隔离（电脑可用有线网线）。
- **Windows 防火墙**：放行 Python 专用网络访问或手动放行 TCP `8765` 端口。
- **代理 / 虚拟网卡干扰**：网卡自动排序无法保证覆盖所有虚拟网卡场景，可在控制台「局域网网卡」下拉框手动切换为真实局域网 IP。

</details>

<details>
<summary><b>2. Docker 启动后访问 /console 或配对扩展提示 403？</b></summary>

- Docker Desktop（Windows / macOS）或桥接网络下，容器看到的宿主来源 IP 常为网桥网关而非 `127.0.0.1`。
- `HOST_LAN_IP` 仅用于二维码，`ALLOW_REMOTE_CONSOLE=true` 亦不解除配对兑换与控制轮询的回环校验（且会向局域网暴露管理面，不推荐开启）。
- Linux 可在 `docker-compose.yml` 启用 `network_mode: host` 并同时注释 `ports` 段；Windows / macOS 建议改用原生启动（`start.bat` / `bash start.sh`）。

</details>

<details>
<summary><b>3. 上传动画 WebP 返回 422，但服务已启动且 /health 返回 200？</b></summary>

- 缺少 FFmpeg 时，服务仍可启动、`start.bat --check` 可通过、`/health` 也返回 `200`（此时 `"ffmpeg_ok": false`），静图与符合条件的多帧小动图 GIF 直通仍可工作，但需要 FFmpeg 编码的动画 WebP 或大图 GIF 会返回 `422`。
- 请确认控制台右上角显示 **「FFmpeg 就绪」** 或 `/health` 返回 `"ffmpeg_ok": true`，安装 FFmpeg（Windows `winget install Gyan.FFmpeg` 或放 `bin\ffmpeg.exe`；macOS `brew install ffmpeg`；Ubuntu/Debian `sudo apt-get install -y ffmpeg`）后重启服务，再上传一张动画 WebP 验证 GIF 成品。

</details>

<details>
<summary><b>4. 动图转码报错超限，或微信提示无法添加？</b></summary>

- 默认 `1 MiB` 与 `2.5 MiB` 为应用内体积预设，逐档降至 Tier 6（`160px / 6fps / 32色`）仍超过目标时转码会直接报错而不产出超限文件；若仅作高清保存可在控制台切至 `2.5 MiB` 预设后重试。
- 不同微信客户端版本对表情体积和格式的处理存在差异，建议保持默认 `1 MiB` 兼容预设并开启「静图转 GIF」。

</details>

<details>
<summary><b>5. 重置二维码密钥后，重启服务为何恢复了旧密钥？</b></summary>

- 若当前环境或 `.env` 文件中固定配置了 `WALL_ACCESS_KEY`，控制台「重置二维码密钥」仅在当前进程生效，重启后会再次加载固定值；如需持久化生效，请留空环境变量或同步更新 `.env`。

</details>

---

## 更新计划

- [x] 抖音私信动图（动画 WebP / GIF）小 GIF 直通、6 档 FFmpeg 压缩与静图转双帧 GIF89a（`?as_gif=1`）
- [x] 单 / 双账号私信采集、6 位一次性配对码、局域网网卡优选与微信 H5 表情墙
- [x] Windows / macOS / Linux 原生启动脚本、Docker Compose 部署与 GitHub Actions CI
- [ ] **下一迭代**：支持在抖音网页版 **评论区与个人收藏页** 通过悬浮按钮 / 右键菜单一键采集表情包

版本变更记录见 [CHANGELOG.md](CHANGELOG.md)。

---

## 开发贡献

欢迎提交 Issue 或 Pull Request。建议在干净的开发环境中激活虚拟环境（`.venv`），确保 FFmpeg 与 **Node.js 20**（与 CI 一致）可用，本地完成检查后再提交 PR 等待 GitHub Actions CI 验收：

```bash
# 安装测试依赖（建议先激活 .venv）
python -m pip install -r requirements-dev.txt

# 后端单元测试与真实 FFmpeg 转码测试
python -m pytest -v

# 浏览器扩展单元测试（Node.js 20，与 CI 对齐）
node --test tests/extension/*.test.cjs

# 开源卫生、单文件 2 MiB 上限与敏感信息扫描
python scripts/check_secrets.py
```

> [!NOTE]
> `scripts/check_secrets.py` 会扫描整个工作树，若当前目录存在未跟踪的本地 `.env` 文件会触发扫描失败。建议在干净的工作副本中执行扫描，**切勿误删个人配置文件**。

---

## 开源许可证

本项目软件源代码采用 **[MIT License](LICENSE)** 开源（依据 MIT 许可条款，允许对本软件代码进行使用、修改、分发与商业应用）。

---

## 使用与素材合规提醒

> [!WARNING]
> **软件许可与表情素材版权相互独立。** MIT 许可证仅约束本仓库的软件源代码，不授予任何第三方表情或图片素材的版权授权。本工具仅用于个人本地图片格式转换与局域网传输，请勿将**未获相应授权的第三方素材**用于批量抓取、侵权传播、商业用途或违反相关平台服务协议的行为，使用者需自行承担由此产生的全部责任。

---

## 致谢

- [FastAPI](https://fastapi.tiangolo.com/) & [Uvicorn](https://uvicorn.dev/) —— 本地后端接口与服务框架
- [FFmpeg](https://ffmpeg.org/) & [Pillow](https://python-pillow.org/) —— 动画 WebP 解码、调色板压缩与 GIF89a 封装
- [Segno](https://segno.readthedocs.io/) —— 离线轻量 SVG 二维码生成
