#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if ! command -v docker >/dev/null 2>&1; then
  echo "[错误] 未检测到 docker，请先安装 Docker 或运行 ./start.sh"
  exit 1
fi

mkdir -p "$SCRIPT_DIR/data"

# Detect real host LAN IPv4 (macOS / Linux) to pass into Docker container for QR generation
detect_host_ip() {
  if command -v python3 >/dev/null 2>&1; then
    python3 -c '
import ipaddress, socket
BLOCKED = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("100.64.0.0/10"),
)
for target in ("223.5.5.5", "8.8.8.8"):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((target, 80))
        ip = s.getsockname()[0]
        addr = ipaddress.IPv4Address(ip)
        if not any(addr in net for net in BLOCKED):
            print(ip)
            break
    except (OSError, ValueError):
        pass
    finally:
        s.close()
' 2>/dev/null || true
  fi
}

if [ -z "${HOST_LAN_IP:-}" ]; then
  HOST_LAN_IP="$(detect_host_ip)"
  export HOST_LAN_IP
fi

if [ -n "${HOST_LAN_IP:-}" ]; then
  echo "[局域网] 已识别宿主机 IP: $HOST_LAN_IP"
else
  echo "[提示] 未自动识别到宿主机局域网 IP，启动后可在控制台手动填入。"
fi

docker compose up -d --build

PORT_NUM="${PORT:-}"
if [ -z "$PORT_NUM" ] && [ -f ".env" ]; then
  PORT_NUM="$(sed -n 's/^[[:space:]]*PORT[[:space:]]*=[[:space:]]*\([0-9][0-9]*\).*/\1/p' .env | tail -n 1 || true)"
fi
PORT_NUM="${PORT_NUM:-8765}"
echo "启动完成！请在电脑浏览器打开: http://127.0.0.1:${PORT_NUM}/console"
